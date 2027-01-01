# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Recovery Source Exporters
"""Provider-neutral database, filesystem, and object-source exporters."""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

from fluctara.commerce.object_storage import validate_s3_endpoint_origin
from fluctara.contracts.recovery import (
    BundleFileKind,
    FilesystemResourceSource,
    PostgreSQLDatabaseSource,
    RecoveryPlan,
    ResourceClass,
    S3ResourceSource,
    SQLiteDatabaseSource,
)
from fluctara.ops._process import run_command
from fluctara.ops._recovery_postgres import client_settings
from fluctara.ops.sqlite_backup import DatabaseSpec, create_sqlite_backups, sha256_file

_CHUNK_SIZE = 1024 * 1024


class RecoverySourceError(RuntimeError):
    """Raised when one declared recovery source cannot be exported safely."""


@dataclass(frozen=True)
class ExportedFile:
    """Temporary plaintext file and its non-secret recovery identity."""

    role: str
    relative_path: str
    file_kind: BundleFileKind
    resource_class: ResourceClass | None
    path: Path


def export_recovery_sources(plan: RecoveryPlan, scratch: Path) -> list[ExportedFile]:
    """Export every planned source into bounded plaintext scratch storage."""
    exports: list[ExportedFile] = []
    for database in plan.databases:
        if isinstance(database, SQLiteDatabaseSource):
            exports.append(_export_sqlite(database, scratch))
        else:
            exports.append(_export_postgres(database, scratch))
    for resource in plan.resources:
        if isinstance(resource, FilesystemResourceSource):
            exports.extend(_export_filesystem(resource))
        else:
            exports.extend(_export_s3(resource, scratch))
    return exports


def _export_sqlite(source: SQLiteDatabaseSource, scratch: Path) -> ExportedFile:
    """Create a SQLite backup and identify its database file for the bundle."""
    backup_root = scratch / f"sqlite-{source.role}"
    manifest_path = create_sqlite_backups(
        [DatabaseSpec(source.role, Path(source.source_path))],
        backup_root,
        reason="portable_recovery_bundle",
    )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    backup_path = Path(str(manifest["entries"][0]["backup_path"]))
    return ExportedFile(
        role=source.role,
        relative_path=f"databases/{source.role}.sqlite3",
        file_kind=BundleFileKind.SQLITE_DATABASE,
        resource_class=None,
        path=backup_path,
    )


def _export_postgres(source: PostgreSQLDatabaseSource, scratch: Path) -> ExportedFile:
    """Dump the configured PostgreSQL database to an archive in the scratch directory."""
    database_url = _required_environment(source.source_url_env, "source database URL")
    archive = scratch / f"postgres-{source.role}.dump"
    command = (
        source.dump_executable,
        "--format=custom",
        "--no-password",
        "--no-owner",
        "--no-privileges",
        f"--file={archive}",
    )
    try:
        env, _ = client_settings(
            database_url, source.dump_executable, restoring=False, error_type=RecoverySourceError
        )
        result = run_command(command, env=env, timeout=3600)
    except OSError, subprocess.SubprocessError:
        raise RecoverySourceError("PostgreSQL portable export could not start") from None
    if result.returncode != 0 or not archive.is_file() or archive.stat().st_size == 0:
        raise RecoverySourceError("PostgreSQL portable export failed")
    archive.chmod(0o600)
    return ExportedFile(
        role=source.role,
        relative_path=f"databases/{source.role}.pgcustom",
        file_kind=BundleFileKind.POSTGRES_ARCHIVE,
        resource_class=None,
        path=archive,
    )


def _export_filesystem(source: FilesystemResourceSource) -> list[ExportedFile]:
    """Collect files in deterministic order and reject symbolic links within the tree."""
    root = Path(source.source_path).expanduser().resolve()
    if root.is_symlink() or not root.exists():
        raise RecoverySourceError("filesystem recovery source is missing or unsafe")
    candidates = [root] if root.is_file() else sorted(root.rglob("*"))
    exports: list[ExportedFile] = []
    for candidate in candidates:
        if candidate.is_symlink():
            raise RecoverySourceError("filesystem recovery source contains a symlink")
        if candidate.is_dir():
            continue
        if not candidate.is_file():
            raise RecoverySourceError("filesystem recovery source contains a special file")
        relative = candidate.name if root.is_file() else candidate.relative_to(root).as_posix()
        exports.append(
            ExportedFile(
                role=source.role,
                relative_path=f"resources/{source.role}/{_safe_relative(relative)}",
                file_kind=BundleFileKind.RESOURCE,
                resource_class=source.resource_class,
                path=candidate,
            )
        )
    if not exports:
        raise RecoverySourceError("filesystem recovery source contains no regular files")
    return exports


def _export_s3(source: S3ResourceSource, scratch: Path) -> list[ExportedFile]:
    """Fetch objects under the configured prefix and reject an empty export."""
    try:
        origin, _ = validate_s3_endpoint_origin(source.endpoint_url)
    except ValueError as exc:
        raise RecoverySourceError("S3-compatible endpoint is unsafe") from exc
    access_key = _required_environment(source.access_key_env, "object access key")
    secret_key = _required_environment(source.secret_key_env, "object secret key")
    # boto3 is a core dependency, imported here only on first use; the handler below names it.
    import boto3
    from botocore.client import Config
    from botocore.exceptions import BotoCoreError, ClientError

    try:
        client: Any = boto3.client(
            "s3",
            region_name=source.region,
            endpoint_url=origin,
            aws_access_key_id=access_key,
            aws_secret_access_key=secret_key,
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                retries={"max_attempts": 2, "mode": "standard"},
                connect_timeout=5,
                read_timeout=30,
            ),
        )
        pages = client.get_paginator("list_objects_v2").paginate(
            Bucket=source.bucket,
            Prefix=f"{source.prefix}/",
        )
        exports: list[ExportedFile] = []
        for page in pages:
            for item in page.get("Contents", []):
                key = str(item["Key"])
                relative = _object_relative(source.prefix, key)
                target = scratch / "s3" / source.role / relative
                target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                metadata = client.head_object(Bucket=source.bucket, Key=key)
                expected_digest = metadata.get("Metadata", {}).get("sha256")
                if expected_digest is None:
                    raise RecoverySourceError("object master is missing SHA-256 metadata")
                with target.open("xb") as stream:
                    body = client.get_object(Bucket=source.bucket, Key=key)["Body"]
                    try:
                        while chunk := body.read(_CHUNK_SIZE):
                            stream.write(chunk)
                    finally:
                        body.close()
                target.chmod(0o600)
                if sha256_file(target) != expected_digest:
                    raise RecoverySourceError("object master SHA-256 metadata does not match")
                exports.append(
                    ExportedFile(
                        role=source.role,
                        relative_path=f"resources/{source.role}/{relative}",
                        file_kind=BundleFileKind.RESOURCE,
                        resource_class=source.resource_class,
                        path=target,
                    )
                )
    except (BotoCoreError, ClientError) as exc:
        raise RecoverySourceError("S3-compatible provider exit failed") from exc
    if not exports:
        raise RecoverySourceError("S3-compatible recovery prefix contains no objects")
    return exports


def _required_environment(name: str, purpose: str) -> str:
    """Read a required environment value and report its purpose if missing."""
    value = os.environ.get(name)
    if not value:
        raise RecoverySourceError(f"{purpose} environment reference is unset")
    return value


def _object_relative(prefix: str, key: str) -> str:
    """Strip the configured prefix from an object key and validate the remaining path."""
    expected = f"{prefix}/"
    if not key.startswith(expected):
        raise RecoverySourceError("object key escapes the configured prefix")
    return _safe_relative(key[len(expected) :])


def _safe_relative(value: str) -> str:
    """Require a nonempty relative POSIX path without parent traversal."""
    path = PurePosixPath(value)
    if path.is_absolute() or not path.parts or any(part in {"", ".", ".."} for part in path.parts):
        raise RecoverySourceError("recovery source path is unsafe")
    return path.as_posix()


__all__ = ["ExportedFile", "RecoverySourceError", "export_recovery_sources"]
