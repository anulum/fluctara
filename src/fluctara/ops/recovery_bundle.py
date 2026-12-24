# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Portable Recovery Bundle
"""Create encrypted, authenticated, provider-neutral recovery bundles."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import shutil
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from pydantic import ValidationError

from fluctara.contracts.recovery import (
    RECOVERY_MANIFEST_SCHEMA_V1,
    BundleEntry,
    RecoveryManifest,
    RecoveryPlan,
    canonical_recovery_json,
    recovery_digest,
)
from fluctara.ops.recovery_sources import (
    ExportedFile,
    RecoverySourceError,
    export_recovery_sources,
)
from fluctara.ops.sqlite_backup import sha256_file

BUNDLE_MARKER = ".fluctara-recovery-bundle"
MANIFEST_NAME = "recovery-manifest.json"
SIGNATURE_NAME = "recovery-manifest.hmac"


class RecoveryBundleError(RuntimeError):
    """Raised when a portable recovery bundle cannot be created safely."""


def load_recovery_plan(path: Path) -> RecoveryPlan:
    """Load one strict recovery plan from private operator storage."""
    try:
        return RecoveryPlan.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValidationError) as exc:
        raise RecoveryBundleError("recovery plan is not valid readable JSON") from exc


def create_recovery_bundle(
    plan: RecoveryPlan,
    bundle_root: Path,
    *,
    now: datetime | None = None,
) -> Path:
    """Create one append-only encrypted recovery bundle.

    Secret values are read only from the named recovery and provider
    environment references. They are never included in subprocess arguments,
    manifests, exceptions, reports, or logs.
    """
    created_at = _utc(now or datetime.now(UTC))
    rpo_seconds = int((created_at - plan.recovery_point_at).total_seconds())
    if rpo_seconds < 0:
        raise RecoveryBundleError("recovery point cannot be in the future")
    if rpo_seconds > plan.maximum_rpo_seconds:
        raise RecoveryBundleError("recovery point exceeds the maximum RPO")
    recovery_key = read_recovery_key(plan.recovery_key_env)
    root = bundle_root.expanduser().resolve()
    if root.exists():
        raise RecoveryBundleError("recovery bundle destination already exists")
    temporary = root.with_name(f".{root.name}.{secrets.token_hex(8)}.tmp")
    temporary_created = False
    try:
        root.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        temporary.mkdir(mode=0o700)
        temporary_created = True
        (temporary / BUNDLE_MARKER).write_text(
            RECOVERY_MANIFEST_SCHEMA_V1 + "\n",
            encoding="utf-8",
        )
        (temporary / BUNDLE_MARKER).chmod(0o600)
        entries = _export_and_encrypt(plan, temporary, recovery_key)
        manifest = RecoveryManifest(
            schema_version="fluctara.recovery-manifest.v1",
            plan_id=plan.plan_id,
            plan_sha256=recovery_digest(plan),
            created_at=created_at,
            recovery_point_at=plan.recovery_point_at,
            maximum_rpo_seconds=plan.maximum_rpo_seconds,
            primary_key_reference=plan.primary_key_env,
            recovery_key_reference=plan.recovery_key_env,
            config_references=plan.config_references,
            entries=entries,
        )
        _write_manifest(temporary, manifest, recovery_key)
        temporary.replace(root)
    except OSError as exc:
        if temporary_created:
            _remove_task_directory(temporary)
        raise RecoveryBundleError("recovery bundle filesystem operation failed") from exc
    except Exception:
        _remove_task_directory(temporary)
        raise
    return root / MANIFEST_NAME


def verify_recovery_bundle(
    manifest_path: Path,
    *,
    recovery_key_env: str,
) -> RecoveryManifest:
    """Authenticate a manifest and every encrypted payload without decrypting it."""
    manifest_file = manifest_path.expanduser().resolve()
    root = manifest_file.parent
    _require_bundle_root(root)
    try:
        raw = manifest_file.read_bytes()
        supplied_signature = (root / SIGNATURE_NAME).read_text(encoding="ascii").strip()
        manifest = RecoveryManifest.model_validate_json(raw)
    except (OSError, UnicodeError, ValidationError) as exc:
        raise RecoveryBundleError("recovery bundle metadata is invalid") from exc
    if manifest.recovery_key_reference != recovery_key_env:
        raise RecoveryBundleError("recovery key reference does not match the manifest")
    key = read_recovery_key(recovery_key_env)
    expected_signature = hmac.new(_authentication_key(key), raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(supplied_signature, expected_signature):
        raise RecoveryBundleError("recovery manifest authentication failed")
    seen_paths: set[str] = set()
    for entry in manifest.entries:
        if entry.encrypted_path in seen_paths:
            raise RecoveryBundleError("recovery bundle contains a duplicate payload path")
        seen_paths.add(entry.encrypted_path)
        payload = _inside(root, entry.encrypted_path)
        if not payload.is_file() or payload.is_symlink():
            raise RecoveryBundleError("recovery payload is missing or unsafe")
        if payload.stat().st_size != entry.encrypted_size:
            raise RecoveryBundleError("recovery payload size verification failed")
        if sha256_file(payload) != entry.encrypted_sha256:
            raise RecoveryBundleError("recovery payload checksum verification failed")
    return manifest


def decrypt_bundle_entry(
    root: Path,
    entry: BundleEntry,
    destination: Path,
    *,
    recovery_key: bytes,
) -> None:
    """Decrypt and verify one payload into a new private file."""
    source = _inside(root.resolve(), entry.encrypted_path)
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if destination.exists() or destination.is_symlink():
        raise RecoveryBundleError("recovery destination already exists")
    try:
        nonce = base64.b64decode(entry.nonce_base64, validate=True)
        ciphertext = source.read_bytes()
        plaintext = AESGCM(_encryption_key(recovery_key)).decrypt(
            nonce,
            ciphertext,
            _entry_aad(entry),
        )
    except (InvalidTag, OSError, ValueError) as exc:
        raise RecoveryBundleError("recovery payload decryption failed") from exc
    if len(plaintext) != entry.plaintext_size:
        raise RecoveryBundleError("recovery plaintext size verification failed")
    if hashlib.sha256(plaintext).hexdigest() != entry.plaintext_sha256:
        raise RecoveryBundleError("recovery plaintext checksum verification failed")
    _write_private(destination, plaintext)


def read_recovery_key(environment_name: str) -> bytes:
    """Read one exact 32-byte base64 recovery key without exposing its value."""
    encoded = os.environ.get(environment_name)
    if encoded is None:
        raise RecoveryBundleError("recovery key environment reference is unset")
    try:
        key = base64.b64decode(encoded, validate=True)
    except ValueError as exc:
        raise RecoveryBundleError("recovery key is not valid base64") from exc
    if len(key) != 32:
        raise RecoveryBundleError("recovery key must decode to exactly 32 bytes")
    return key


def _export_and_encrypt(
    plan: RecoveryPlan,
    root: Path,
    recovery_key: bytes,
) -> tuple[BundleEntry, ...]:
    """Export the planned sources in private scratch space and encrypt each payload in order."""
    payload_root = root / "payload"
    payload_root.mkdir(mode=0o700)
    entries: list[BundleEntry] = []
    with tempfile.TemporaryDirectory(prefix="fluctara-recovery-") as scratch_name:
        scratch = Path(scratch_name)
        try:
            exports = export_recovery_sources(plan, scratch)
        except RecoverySourceError as exc:
            raise RecoveryBundleError(str(exc)) from exc
        for index, exported in enumerate(exports):
            entries.append(
                _encrypt_export(exported, payload_root / f"{index:08d}.enc", recovery_key)
            )
    return tuple(entries)


def _encrypt_export(exported: ExportedFile, target: Path, recovery_key: bytes) -> BundleEntry:
    """Encrypt one exported file and record the plaintext and ciphertext digests."""
    plaintext = exported.path.read_bytes()
    plaintext_digest = hashlib.sha256(plaintext).hexdigest()
    nonce = secrets.token_bytes(12)
    prototype = BundleEntry(
        role=exported.role,
        relative_path=exported.relative_path,
        file_kind=exported.file_kind,
        resource_class=exported.resource_class,
        plaintext_size=len(plaintext),
        plaintext_sha256=plaintext_digest,
        encrypted_path=f"payload/{target.name}",
        encrypted_size=0,
        encrypted_sha256="0" * 64,
        nonce_base64=base64.b64encode(nonce).decode("ascii"),
    )
    ciphertext = AESGCM(_encryption_key(recovery_key)).encrypt(
        nonce,
        plaintext,
        _entry_aad(prototype),
    )
    _write_private(target, ciphertext)
    return prototype.model_copy(
        update={
            "encrypted_size": len(ciphertext),
            "encrypted_sha256": hashlib.sha256(ciphertext).hexdigest(),
        }
    )


def _entry_aad(entry: BundleEntry) -> bytes:
    """Encode the file identity and plaintext metadata as authenticated data."""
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


def _write_manifest(root: Path, manifest: RecoveryManifest, recovery_key: bytes) -> None:
    """Write the canonical manifest and its authentication tag to separate files."""
    rendered = (canonical_recovery_json(manifest) + "\n").encode()
    signature = hmac.new(_authentication_key(recovery_key), rendered, hashlib.sha256).hexdigest()
    _write_private(root / MANIFEST_NAME, rendered)
    _write_private(root / SIGNATURE_NAME, (signature + "\n").encode("ascii"))


def _write_private(path: Path, payload: bytes) -> None:
    """Create an owner-only file exclusively and flush the payload to disk."""
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())


def _authentication_key(key: bytes) -> bytes:
    """Derive the key used to authenticate the recovery manifest."""
    return _derive_key(key, b"fluctara-recovery-manifest-auth-v1")


def _encryption_key(key: bytes) -> bytes:
    """Derive the key used to encrypt recovery payloads."""
    return _derive_key(key, b"fluctara-recovery-payload-encryption-v1")


def _derive_key(key: bytes, info: bytes) -> bytes:
    """Derive a 32-byte key for the supplied purpose using HKDF with SHA-256."""
    return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(key)


def _inside(root: Path, relative: str) -> Path:
    """Resolve a bundle path and reject paths that escape the root."""
    candidate = (root / relative).resolve()
    if not candidate.is_relative_to(root):
        raise RecoveryBundleError("recovery path escapes its bundle root")
    return candidate


def _require_bundle_root(root: Path) -> None:
    """Require a valid bundle marker and reject symbolic links to the marker."""
    marker = root / BUNDLE_MARKER
    if not marker.is_file() or marker.is_symlink():
        raise RecoveryBundleError("recovery bundle marker is missing")
    if marker.read_text(encoding="utf-8").strip() != RECOVERY_MANIFEST_SCHEMA_V1:
        raise RecoveryBundleError("recovery bundle marker is invalid")


def _remove_task_directory(path: Path) -> None:
    """Remove the task directory and all of its contents."""
    shutil.rmtree(path)


def _utc(value: datetime) -> datetime:
    """Require an explicit UTC offset and convert the bundle timestamp to UTC."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise RecoveryBundleError("recovery timestamp must include a UTC offset")
    return value.astimezone(UTC)


__all__ = [
    "BUNDLE_MARKER",
    "MANIFEST_NAME",
    "RecoveryBundleError",
    "create_recovery_bundle",
    "decrypt_bundle_entry",
    "load_recovery_plan",
    "read_recovery_key",
    "verify_recovery_bundle",
]
