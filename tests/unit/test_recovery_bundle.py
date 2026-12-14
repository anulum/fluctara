# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Recovery Bundle Tests
"""Real-file encryption, authentication, provider adapter, and cleanup tests."""

from __future__ import annotations

import base64
import hashlib
import hmac
import io
import json
import os
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import boto3
import pytest
from botocore.exceptions import EndpointConnectionError
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from pydantic import ValidationError

from fluctara.contracts.recovery import (
    CommerceContinuityCanary,
    ConfigReference,
    ContinuityStep,
    DeletionGuard,
    FilesystemResourceSource,
    RecoveryPlan,
    ResourceClass,
    S3ResourceSource,
    SQLiteDatabaseSource,
)
from fluctara.ops import recovery_bundle
from fluctara.ops.recovery_bundle import (
    BUNDLE_MARKER,
    MANIFEST_NAME,
    SIGNATURE_NAME,
    RecoveryBundleError,
    create_recovery_bundle,
    decrypt_bundle_entry,
    load_recovery_plan,
    read_recovery_key,
    verify_recovery_bundle,
)

NOW = datetime(2026, 8, 27, 21, 0, tzinfo=UTC)
KEY = b"r" * 32


def _database(path: Path) -> None:
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute("CREATE TABLE evidence (id TEXT PRIMARY KEY, value TEXT NOT NULL)")
        connection.execute("INSERT INTO evidence VALUES ('one', 'portable')")


def _resource_sources(tmp_path: Path) -> tuple[FilesystemResourceSource, ...]:
    sources = []
    for resource_class in ResourceClass:
        root = tmp_path / resource_class.value
        root.mkdir()
        (root / "record.bin").write_bytes(f"payload:{resource_class.value}".encode())
        sources.append(
            FilesystemResourceSource(
                kind="filesystem",
                role=f"resource-{resource_class.value.replace('_', '-')}",
                resource_class=resource_class,
                source_path=str(root),
            )
        )
    return tuple(sources)


def _plan(tmp_path: Path, *, resources: tuple[Any, ...] | None = None) -> RecoveryPlan:
    database = tmp_path / "source.db"
    if not database.exists():
        _database(database)
    return RecoveryPlan(
        schema_version="fluctara.recovery-plan.v1",
        plan_id="portable-nightly",
        recovery_point_at=NOW,
        maximum_rpo_seconds=3600,
        maximum_rto_seconds=600,
        primary_key_env="FLUCTARA_PRIMARY_DATA_KEY",
        recovery_key_env="FLUCTARA_OFFLINE_RECOVERY_KEY",
        databases=(
            SQLiteDatabaseSource(
                kind="sqlite_online",
                role="commerce",
                source_path=str(database),
            ),
        ),
        resources=resources or _resource_sources(tmp_path),
        config_references=(
            ConfigReference(environment_name="FLUCTARA_DB_URL", purpose="database-runtime"),
        ),
        commerce_canary=CommerceContinuityCanary(
            database_role="commerce",
            asset_resource_role="resource-object-masters",
            merchant_id="merchant-main",
            subject_user_id="alice",
            entitlement_id="entitlement-one",
            asset_id="asset-one",
        ),
        deletion_guard=DeletionGuard(database_role="commerce"),
        continuity_steps=(
            ContinuityStep(stage="incident-open", audience="operators", channel_reference="ops"),
            ContinuityStep(stage="restore-ready", audience="customers", channel_reference="web"),
            ContinuityStep(
                stage="incident-close", audience="reviewers", channel_reference="ledger"
            ),
        ),
    )


@pytest.fixture(autouse=True)
def _recovery_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLUCTARA_OFFLINE_RECOVERY_KEY", base64.b64encode(KEY).decode())
    monkeypatch.delenv("FLUCTARA_PRIMARY_DATA_KEY", raising=False)


def test_bundle_encrypts_authenticates_and_decrypts_real_files(tmp_path: Path) -> None:
    plan = _plan(tmp_path)
    manifest_path = create_recovery_bundle(plan, tmp_path / "bundle", now=NOW)
    assert manifest_path.name == MANIFEST_NAME
    manifest = verify_recovery_bundle(
        manifest_path,
        recovery_key_env=plan.recovery_key_env,
    )
    assert len(manifest.entries) == 8
    assert {entry.role for entry in manifest.entries} == {
        "commerce",
        *(source.role for source in plan.resources),
    }
    rendered_bundle = b"".join(
        path.read_bytes() for path in manifest_path.parent.rglob("*") if path.is_file()
    )
    assert b"payload:object_masters" not in rendered_bundle
    destination = tmp_path / "plain" / "restored.db"
    decrypt_bundle_entry(
        manifest_path.parent,
        manifest.entries[0],
        destination,
        recovery_key=KEY,
    )
    with closing(sqlite3.connect(destination)) as connection, connection:
        assert connection.execute("SELECT value FROM evidence").fetchone() == ("portable",)
    assert oct(destination.stat().st_mode & 0o777) == "0o600"


def test_bundle_rejects_rpo_existing_destination_and_bad_keys(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = _plan(tmp_path)
    with pytest.raises(RecoveryBundleError, match="future"):
        create_recovery_bundle(plan, tmp_path / "future", now=NOW - timedelta(seconds=1))
    with pytest.raises(RecoveryBundleError, match="RPO"):
        create_recovery_bundle(plan, tmp_path / "stale", now=NOW + timedelta(hours=2))
    existing = tmp_path / "existing"
    existing.mkdir()
    with pytest.raises(RecoveryBundleError, match="already exists"):
        create_recovery_bundle(plan, existing, now=NOW)
    monkeypatch.delenv(plan.recovery_key_env)
    with pytest.raises(RecoveryBundleError, match="unset"):
        read_recovery_key(plan.recovery_key_env)
    monkeypatch.setenv(plan.recovery_key_env, "not-base64")
    with pytest.raises(RecoveryBundleError, match="base64"):
        read_recovery_key(plan.recovery_key_env)
    monkeypatch.setenv(plan.recovery_key_env, base64.b64encode(b"short").decode())
    with pytest.raises(RecoveryBundleError, match="32 bytes"):
        read_recovery_key(plan.recovery_key_env)


def test_bundle_detects_manifest_payload_and_reference_tampering(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = _plan(tmp_path)
    manifest_path = create_recovery_bundle(plan, tmp_path / "bundle", now=NOW)
    with pytest.raises(RecoveryBundleError, match="reference"):
        verify_recovery_bundle(manifest_path, recovery_key_env="FLUCTARA_OTHER_RECOVERY_KEY")
    monkeypatch.setenv("FLUCTARA_OTHER_RECOVERY_KEY", base64.b64encode(KEY).decode())
    with pytest.raises(RecoveryBundleError, match="reference"):
        verify_recovery_bundle(manifest_path, recovery_key_env="FLUCTARA_OTHER_RECOVERY_KEY")

    original = manifest_path.read_bytes()
    manifest_path.write_bytes(original.replace(b"portable-nightly", b"portable-tampered"))
    with pytest.raises(RecoveryBundleError, match="authentication"):
        verify_recovery_bundle(manifest_path, recovery_key_env=plan.recovery_key_env)
    manifest_path.write_bytes(original)

    manifest = verify_recovery_bundle(manifest_path, recovery_key_env=plan.recovery_key_env)
    payload = manifest_path.parent / manifest.entries[0].encrypted_path
    payload.write_bytes(payload.read_bytes() + b"tamper")
    with pytest.raises(RecoveryBundleError, match="size"):
        verify_recovery_bundle(manifest_path, recovery_key_env=plan.recovery_key_env)


def _resign_manifest(manifest_path: Path, raw: dict[str, Any]) -> None:
    rendered = (json.dumps(raw, sort_keys=True, separators=(",", ":")) + "\n").encode()
    auth_key = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=None,
        info=b"fluctara-recovery-manifest-auth-v1",
    ).derive(KEY)
    signature = hmac.new(auth_key, rendered, hashlib.sha256).hexdigest()
    manifest_path.write_bytes(rendered)
    (manifest_path.parent / SIGNATURE_NAME).write_text(signature + "\n")


def _entry_aad(entry: Any) -> bytes:
    return json.dumps(
        {
            "file_kind": entry.file_kind.value,
            "plaintext_sha256": entry.plaintext_sha256,
            "plaintext_size": entry.plaintext_size,
            "relative_path": entry.relative_path,
            "resource_class": entry.resource_class.value if entry.resource_class else None,
            "role": entry.role,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode()


def _encryption_key() -> bytes:
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=None,
        info=b"fluctara-recovery-payload-encryption-v1",
    ).derive(KEY)


def test_verifier_rejects_missing_metadata_duplicate_payload_checksum_and_marker(
    tmp_path: Path,
) -> None:
    plan = _plan(tmp_path)
    missing = create_recovery_bundle(plan, tmp_path / "missing", now=NOW)
    missing.unlink()
    with pytest.raises(RecoveryBundleError, match="metadata"):
        verify_recovery_bundle(missing, recovery_key_env=plan.recovery_key_env)

    duplicate = create_recovery_bundle(plan, tmp_path / "duplicate", now=NOW)
    raw = json.loads(duplicate.read_text())
    raw["entries"][1]["encrypted_path"] = raw["entries"][0]["encrypted_path"]
    _resign_manifest(duplicate, raw)
    with pytest.raises(RecoveryBundleError, match="duplicate"):
        verify_recovery_bundle(duplicate, recovery_key_env=plan.recovery_key_env)

    checksum = create_recovery_bundle(plan, tmp_path / "checksum", now=NOW)
    manifest = verify_recovery_bundle(checksum, recovery_key_env=plan.recovery_key_env)
    payload = checksum.parent / manifest.entries[0].encrypted_path
    changed = bytearray(payload.read_bytes())
    changed[0] ^= 1
    payload.write_bytes(changed)
    with pytest.raises(RecoveryBundleError, match="checksum"):
        verify_recovery_bundle(checksum, recovery_key_env=plan.recovery_key_env)

    missing_payload = create_recovery_bundle(plan, tmp_path / "missing-payload", now=NOW)
    missing_manifest = verify_recovery_bundle(
        missing_payload,
        recovery_key_env=plan.recovery_key_env,
    )
    (missing_payload.parent / missing_manifest.entries[0].encrypted_path).unlink()
    with pytest.raises(RecoveryBundleError, match="missing or unsafe"):
        verify_recovery_bundle(missing_payload, recovery_key_env=plan.recovery_key_env)

    marker = create_recovery_bundle(plan, tmp_path / "marker", now=NOW)
    (marker.parent / BUNDLE_MARKER).write_text("wrong\n")
    with pytest.raises(RecoveryBundleError, match="marker is invalid"):
        verify_recovery_bundle(marker, recovery_key_env=plan.recovery_key_env)
    (marker.parent / BUNDLE_MARKER).unlink()
    with pytest.raises(RecoveryBundleError, match="marker is missing"):
        verify_recovery_bundle(marker, recovery_key_env=plan.recovery_key_env)


def test_decrypt_rejects_existing_wrong_key_unsafe_and_forged_plaintext_metadata(
    tmp_path: Path,
) -> None:
    plan = _plan(tmp_path)
    manifest_path = create_recovery_bundle(plan, tmp_path / "bundle", now=NOW)
    entry = verify_recovery_bundle(
        manifest_path,
        recovery_key_env=plan.recovery_key_env,
    ).entries[0]
    destination = tmp_path / "plain.db"
    destination.write_bytes(b"existing")
    with pytest.raises(RecoveryBundleError, match="already exists"):
        decrypt_bundle_entry(manifest_path.parent, entry, destination, recovery_key=KEY)
    destination.unlink()
    with pytest.raises(RecoveryBundleError, match="decryption"):
        decrypt_bundle_entry(manifest_path.parent, entry, destination, recovery_key=b"x" * 32)
    unsafe = entry.model_copy(update={"encrypted_path": "../escape.enc"})
    with pytest.raises(RecoveryBundleError, match="escapes"):
        decrypt_bundle_entry(manifest_path.parent, unsafe, destination, recovery_key=KEY)

    plaintext_path = tmp_path / "original.db"
    decrypt_bundle_entry(manifest_path.parent, entry, plaintext_path, recovery_key=KEY)
    plaintext = plaintext_path.read_bytes()
    payload = manifest_path.parent / entry.encrypted_path
    for forged, message in (
        (entry.model_copy(update={"plaintext_size": len(plaintext) + 1}), "size"),
        (entry.model_copy(update={"plaintext_sha256": "f" * 64}), "checksum"),
    ):
        nonce = b"n" * 12
        ciphertext = AESGCM(_encryption_key()).encrypt(nonce, plaintext, _entry_aad(forged))
        payload.write_bytes(ciphertext)
        forged = forged.model_copy(update={"nonce_base64": base64.b64encode(nonce).decode()})
        with pytest.raises(RecoveryBundleError, match=message):
            decrypt_bundle_entry(
                manifest_path.parent,
                forged,
                tmp_path / f"forged-{message}",
                recovery_key=KEY,
            )
    bad_nonce = entry.model_copy(update={"nonce_base64": "not-valid-base64!"})
    with pytest.raises(RecoveryBundleError, match="decryption"):
        decrypt_bundle_entry(
            manifest_path.parent,
            bad_nonce,
            tmp_path / "bad-nonce",
            recovery_key=KEY,
        )


def test_filesystem_sources_reject_empty_symlink_and_special_paths(tmp_path: Path) -> None:
    plan = _plan(tmp_path)
    empty = tmp_path / "empty"
    empty.mkdir()
    resources = list(plan.resources)
    resources[0] = resources[0].model_copy(update={"source_path": str(empty)})
    with pytest.raises(RecoveryBundleError, match="no regular files"):
        create_recovery_bundle(
            RecoveryPlan.model_validate({**plan.model_dump(), "resources": resources}),
            tmp_path / "empty-bundle",
            now=NOW,
        )
    assert not (tmp_path / "empty-bundle").exists()

    linked_root = tmp_path / "linked"
    linked_root.mkdir()
    database = plan.databases[0]
    assert isinstance(database, SQLiteDatabaseSource)
    (linked_root / "record").symlink_to(database.source_path)
    resources[0] = resources[0].model_copy(update={"source_path": str(linked_root)})
    with pytest.raises(RecoveryBundleError, match="symlink"):
        create_recovery_bundle(
            RecoveryPlan.model_validate({**plan.model_dump(), "resources": resources}),
            tmp_path / "linked-bundle",
            now=NOW,
        )

    resources[0] = resources[0].model_copy(update={"source_path": str(tmp_path / "missing")})
    with pytest.raises(RecoveryBundleError, match="missing or unsafe"):
        create_recovery_bundle(
            RecoveryPlan.model_validate({**plan.model_dump(), "resources": resources}),
            tmp_path / "missing-bundle",
            now=NOW,
        )

    special = tmp_path / "special"
    special.mkdir()
    os.mkfifo(special / "queue")
    resources[0] = resources[0].model_copy(update={"source_path": str(special)})
    with pytest.raises(RecoveryBundleError, match="special file"):
        create_recovery_bundle(
            RecoveryPlan.model_validate({**plan.model_dump(), "resources": resources}),
            tmp_path / "special-bundle",
            now=NOW,
        )


def test_single_file_resource_and_plan_loader(tmp_path: Path) -> None:
    plan = _plan(tmp_path)
    one_file = tmp_path / "one-passport.json"
    one_file.write_text("{}")
    resources = list(plan.resources)
    resources[1] = resources[1].model_copy(update={"source_path": str(one_file)})
    file_plan = RecoveryPlan.model_validate({**plan.model_dump(), "resources": resources})
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(file_plan.model_dump_json())
    assert load_recovery_plan(plan_path) == file_plan
    plan_path.write_text("not-json")
    with pytest.raises(RecoveryBundleError, match="valid readable"):
        load_recovery_plan(plan_path)


def test_postgres_export_uses_environment_not_process_arguments(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = _plan(tmp_path)
    tool = tmp_path / "pg-dump-adapter"
    tool.write_text(
        "#!/usr/bin/env python3\n"
        "import os, pathlib, sys\n"
        "assert 'secret-url' not in ' '.join(sys.argv)\n"
        "target = next(x.split('=', 1)[1] for x in sys.argv if x.startswith('--file='))\n"
        "pathlib.Path(target).write_bytes(('archive:' + os.environ['PGDATABASE']).encode())\n"
    )
    tool.chmod(0o700)
    monkeypatch.setenv("FLUCTARA_SOURCE_PG_URL", "secret-url")
    databases = (
        {
            "kind": "postgres_custom",
            "role": "commerce",
            "source_url_env": "FLUCTARA_SOURCE_PG_URL",
            "restore_url_env": "FLUCTARA_RESTORE_PG_URL",
            "dump_executable": str(tool),
            "restore_executable": "pg_restore",
        },
    )
    postgres_plan = RecoveryPlan.model_validate({**plan.model_dump(), "databases": databases})
    manifest = create_recovery_bundle(postgres_plan, tmp_path / "postgres-bundle", now=NOW)
    verified = verify_recovery_bundle(
        manifest,
        recovery_key_env=postgres_plan.recovery_key_env,
    )
    assert verified.entries[0].relative_path.endswith(".pgcustom")


def test_postgres_export_fails_closed_for_missing_environment_and_tool_failure(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = _plan(tmp_path)
    databases = (
        {
            "kind": "postgres_custom",
            "role": "commerce",
            "source_url_env": "FLUCTARA_SOURCE_PG_URL",
            "restore_url_env": "FLUCTARA_RESTORE_PG_URL",
            "dump_executable": str(tmp_path / "missing-tool"),
            "restore_executable": "pg_restore",
        },
    )
    postgres_plan = RecoveryPlan.model_validate({**plan.model_dump(), "databases": databases})
    with pytest.raises(RecoveryBundleError, match="source database URL"):
        create_recovery_bundle(postgres_plan, tmp_path / "missing-env", now=NOW)
    monkeypatch.setenv("FLUCTARA_SOURCE_PG_URL", "private-url")
    with pytest.raises(RecoveryBundleError, match="could not start"):
        create_recovery_bundle(postgres_plan, tmp_path / "missing-tool-bundle", now=NOW)
    failing = tmp_path / "failing-pg-dump"
    failing.write_text("#!/bin/sh\nexit 4\n")
    failing.chmod(0o700)
    databases = ({**databases[0], "dump_executable": str(failing)},)
    failed_plan = RecoveryPlan.model_validate({**plan.model_dump(), "databases": databases})
    with pytest.raises(RecoveryBundleError, match="portable export failed"):
        create_recovery_bundle(failed_plan, tmp_path / "failed-export", now=NOW)


class _Body(io.BytesIO):
    def close(self) -> None:
        super().close()


class _Paginator:
    def paginate(self, **kwargs: str) -> list[dict[str, Any]]:
        assert kwargs == {"Bucket": "private-media", "Prefix": "masters/"}
        return [{"Contents": [{"Key": "masters/asset.bin"}]}]


class _S3Client:
    def get_paginator(self, name: str) -> _Paginator:
        assert name == "list_objects_v2"
        return _Paginator()

    def head_object(self, **kwargs: str) -> dict[str, Any]:
        assert kwargs["Key"] == "masters/asset.bin"
        return {"Metadata": {"sha256": hashlib.sha256(b"s3-object").hexdigest()}}

    def get_object(self, **kwargs: str) -> dict[str, Any]:
        assert kwargs["Bucket"] == "private-media"
        return {"Body": _Body(b"s3-object")}


class _ConfigurableS3Client(_S3Client):
    def __init__(
        self,
        *,
        keys: tuple[str, ...] = ("masters/asset.bin",),
        metadata: str | None = None,
        content: bytes = b"s3-object",
        unavailable: bool = False,
    ) -> None:
        self._keys = keys
        self._metadata = metadata
        self._content = content
        self._unavailable = unavailable

    def get_paginator(self, name: str) -> Any:
        if self._unavailable:
            raise EndpointConnectionError(endpoint_url="http://127.0.0.1:9000")
        keys = self._keys

        class Paginator:
            def paginate(self, **kwargs: str) -> list[dict[str, Any]]:
                return [{"Contents": [{"Key": key} for key in keys]}]

        return Paginator()

    def head_object(self, **kwargs: str) -> dict[str, Any]:
        digest = self._metadata
        return {"Metadata": {} if digest is None else {"sha256": digest}}

    def get_object(self, **kwargs: str) -> dict[str, Any]:
        return {"Body": _Body(self._content)}


def test_s3_compatible_export_uses_digest_metadata(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = _plan(tmp_path)
    monkeypatch.setenv("FLUCTARA_S3_ACCESS_KEY", "access")
    monkeypatch.setenv("FLUCTARA_S3_SECRET_KEY", "secret")
    monkeypatch.setattr(boto3, "client", lambda *args, **kwargs: _S3Client())
    resources = list(plan.resources)
    resources[0] = S3ResourceSource(
        kind="s3_compatible",
        role=resources[0].role,
        resource_class=ResourceClass.OBJECT_MASTERS,
        endpoint_url="http://127.0.0.1:9000",
        region="local-test",
        bucket="private-media",
        prefix="masters",
        access_key_env="FLUCTARA_S3_ACCESS_KEY",
        secret_key_env="FLUCTARA_S3_SECRET_KEY",
    )
    s3_plan = RecoveryPlan.model_validate({**plan.model_dump(), "resources": resources})
    manifest = create_recovery_bundle(s3_plan, tmp_path / "s3-bundle", now=NOW)
    assert verify_recovery_bundle(
        manifest,
        recovery_key_env=s3_plan.recovery_key_env,
    ).entries


def test_s3_contract_rejects_unsafe_prefix_and_embedded_credentials() -> None:
    common = {
        "kind": "s3_compatible",
        "role": "objects",
        "resource_class": ResourceClass.OBJECT_MASTERS,
        "endpoint_url": "https://objects.example.invalid",
        "region": "region-one",
        "bucket": "private-media",
        "prefix": "masters",
        "access_key_env": "FLUCTARA_S3_ACCESS_KEY",
        "secret_key_env": "FLUCTARA_S3_SECRET_KEY",
    }
    with pytest.raises(ValidationError, match="unsafe"):
        S3ResourceSource.model_validate({**common, "prefix": "../masters"})
    with pytest.raises(ValidationError, match="pattern"):
        S3ResourceSource.model_validate({**common, "secret_key_env": "embedded-secret"})


@pytest.mark.parametrize(
    "endpoint",
    (
        "ftp://objects.example.invalid",
        "http://objects.example.invalid",
        "https://objects.example.invalid:8443",
        "https://user@objects.example.invalid",
        "https://user:pass@objects.example.invalid",
        "https://objects.example.invalid/subpath",
        "https://objects.example.invalid/path?query=yes",
        "https://objects.example.invalid/#fragment",
        "https://localhost:9000",
    ),
)
def test_s3_export_rejects_unsafe_endpoints(tmp_path: Path, endpoint: str) -> None:
    plan = _plan(tmp_path)
    resources = list(plan.resources)
    resources[0] = S3ResourceSource(
        kind="s3_compatible",
        role=resources[0].role,
        resource_class=ResourceClass.OBJECT_MASTERS,
        endpoint_url=endpoint,
        region="local-test",
        bucket="private-media",
        prefix="masters",
        access_key_env="FLUCTARA_S3_ACCESS_KEY",
        secret_key_env="FLUCTARA_S3_SECRET_KEY",
    )
    unsafe = RecoveryPlan.model_validate({**plan.model_dump(), "resources": resources})
    with pytest.raises(RecoveryBundleError, match="endpoint is unsafe"):
        create_recovery_bundle(
            unsafe, tmp_path / hashlib.sha256(endpoint.encode()).hexdigest(), now=NOW
        )


@pytest.mark.parametrize(
    ("client", "message"),
    (
        (_ConfigurableS3Client(keys=()), "contains no objects"),
        (_ConfigurableS3Client(metadata=None), "missing SHA-256"),
        (_ConfigurableS3Client(metadata="0" * 64), "does not match"),
        (
            _ConfigurableS3Client(
                keys=("other/asset.bin",),
                metadata=hashlib.sha256(b"s3-object").hexdigest(),
            ),
            "escapes",
        ),
        (
            _ConfigurableS3Client(
                keys=("masters/../asset.bin",),
                metadata=hashlib.sha256(b"s3-object").hexdigest(),
            ),
            "path is unsafe",
        ),
        (_ConfigurableS3Client(unavailable=True), "provider exit failed"),
    ),
)
def test_s3_export_failure_modes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    client: Any,
    message: str,
) -> None:
    plan = _plan(tmp_path)
    monkeypatch.setenv("FLUCTARA_S3_ACCESS_KEY", "access")
    monkeypatch.setenv("FLUCTARA_S3_SECRET_KEY", "secret")
    monkeypatch.setattr(boto3, "client", lambda *args, **kwargs: client)
    resources = list(plan.resources)
    resources[0] = S3ResourceSource(
        kind="s3_compatible",
        role=resources[0].role,
        resource_class=ResourceClass.OBJECT_MASTERS,
        endpoint_url="http://127.0.0.1:9000",
        region="local-test",
        bucket="private-media",
        prefix="masters",
        access_key_env="FLUCTARA_S3_ACCESS_KEY",
        secret_key_env="FLUCTARA_S3_SECRET_KEY",
    )
    failed = RecoveryPlan.model_validate({**plan.model_dump(), "resources": resources})
    with pytest.raises(RecoveryBundleError, match=message):
        create_recovery_bundle(
            failed,
            tmp_path / f"failure-{hashlib.sha256(message.encode()).hexdigest()}",
            now=NOW,
        )


def test_s3_export_requires_named_credentials(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = _plan(tmp_path)
    resources = list(plan.resources)
    resources[0] = S3ResourceSource(
        kind="s3_compatible",
        role=resources[0].role,
        resource_class=ResourceClass.OBJECT_MASTERS,
        endpoint_url="http://127.0.0.1:9000",
        region="local-test",
        bucket="private-media",
        prefix="masters",
        access_key_env="FLUCTARA_S3_ACCESS_KEY",
        secret_key_env="FLUCTARA_S3_SECRET_KEY",
    )
    failed = RecoveryPlan.model_validate({**plan.model_dump(), "resources": resources})
    monkeypatch.delenv("FLUCTARA_S3_ACCESS_KEY", raising=False)
    monkeypatch.delenv("FLUCTARA_S3_SECRET_KEY", raising=False)
    with pytest.raises(RecoveryBundleError, match="object access key"):
        create_recovery_bundle(failed, tmp_path / "missing-access", now=NOW)
    monkeypatch.setenv("FLUCTARA_S3_ACCESS_KEY", "access")
    with pytest.raises(RecoveryBundleError, match="object secret key"):
        create_recovery_bundle(failed, tmp_path / "missing-secret", now=NOW)


def test_bundle_rejects_naive_creation_time(tmp_path: Path) -> None:
    with pytest.raises(RecoveryBundleError, match="UTC offset"):
        create_recovery_bundle(
            _plan(tmp_path),
            tmp_path / "naive-time",
            now=datetime(2026, 8, 27),
        )


def test_bundle_wraps_filesystem_failures_before_and_after_temporary_creation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = _plan(tmp_path)
    original_mkdir = Path.mkdir

    def fail_parent(path: Path, *args: object, **kwargs: object) -> None:
        raise OSError("injected parent failure")

    monkeypatch.setattr(Path, "mkdir", fail_parent)
    with pytest.raises(RecoveryBundleError, match="filesystem operation"):
        create_recovery_bundle(plan, tmp_path / "parent-failure", now=NOW)
    monkeypatch.setattr(Path, "mkdir", original_mkdir)

    def fail_export(plan: RecoveryPlan, scratch: Path) -> list[object]:
        raise OSError("injected export filesystem failure")

    monkeypatch.setattr(recovery_bundle, "export_recovery_sources", fail_export)
    with pytest.raises(RecoveryBundleError, match="filesystem operation"):
        create_recovery_bundle(plan, tmp_path / "export-failure", now=NOW)
    assert not any(tmp_path.glob(".export-failure.*.tmp"))
