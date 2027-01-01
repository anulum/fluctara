# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SQLite online backup and restore safeguards
"""SQLite online backup, verification, and restore primitives.

The functions in this module are the production path behind the operator CLI.
They use SQLite's backup API rather than copying live database files directly,
write a checksum manifest, and fail closed when a backup cannot be verified.

A backup file is a self-contained rollback-journal database. The manifest records
the journal mode the source used, and a restore gives a WAL source's database its
WAL mode back, so the restored service keeps concurrent readers whether or not its
store sets the mode on connect. A manifest without the field restores as written.
"""

from __future__ import annotations

import hashlib
import json
import re
import socket
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, NotRequired, TypedDict, cast

from fluctara.ops._sqlite_snapshot import read_snapshots

ROLE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
MANIFEST_NAME = "manifest.json"
MANIFEST_SCHEMA_VERSION = 1
_JOURNAL_MODES = frozenset({"delete", "truncate", "persist", "memory", "wal", "off"})
"""Journal modes SQLite reports; the manifest accepts only these."""


class BackupError(RuntimeError):
    """Raised when backup, verification, or restore cannot proceed safely."""


class BackupEntryJson(TypedDict):
    """Serialized manifest entry for one SQLite database backup."""

    role: str
    source_path: str
    backup_path: str
    size_bytes: int
    sha256: str
    integrity_check: str
    journal_mode: NotRequired[str]


class BackupManifestJson(TypedDict):
    """Serialized backup manifest written beside the backup files."""

    schema_version: int
    created_at: str
    host: str
    reason: str
    entries: list[BackupEntryJson]


@dataclass(frozen=True)
class DatabaseSpec:
    """A named SQLite database that must be backed up."""

    role: str
    path: Path


@dataclass(frozen=True)
class BackupEntry:
    """Verified metadata for one backed-up SQLite database file."""

    role: str
    source_path: Path
    backup_path: Path
    size_bytes: int
    sha256: str
    integrity_check: str
    journal_mode: str

    def to_json(self) -> BackupEntryJson:
        """Return a JSON-serializable representation of this entry."""
        return {
            "role": self.role,
            "source_path": str(self.source_path),
            "backup_path": str(self.backup_path),
            "size_bytes": self.size_bytes,
            "sha256": self.sha256,
            "integrity_check": self.integrity_check,
            "journal_mode": self.journal_mode,
        }


@dataclass(frozen=True)
class BackupManifest:
    """Metadata proving what was backed up and how it verified."""

    created_at: str
    host: str
    reason: str
    entries: tuple[BackupEntry, ...]

    def to_json(self) -> BackupManifestJson:
        """Return a JSON-serializable manifest body."""
        return {
            "schema_version": MANIFEST_SCHEMA_VERSION,
            "created_at": self.created_at,
            "host": self.host,
            "reason": self.reason,
            "entries": [entry.to_json() for entry in self.entries],
        }


def parse_database_spec(value: str) -> DatabaseSpec:
    """Parse a ``role=/path/to/db`` CLI value into a database specification.

    Parameters
    ----------
    value : str
        CLI value containing a stable role name and a SQLite database path.

    Returns
    -------
    DatabaseSpec
        Parsed role/path pair.

    Raises
    ------
    BackupError
        If the value is malformed or the role name is unsafe.
    """
    role, sep, raw_path = value.partition("=")
    if not sep or not role or not raw_path:
        raise BackupError("database must use role=/path/to/database.sqlite syntax")
    if ROLE_RE.fullmatch(role) is None:
        raise BackupError(f"invalid database role: {role!r}")
    return DatabaseSpec(role=role, path=Path(raw_path))


def create_sqlite_backups(
    databases: list[DatabaseSpec],
    backup_root: Path,
    *,
    reason: str = "manual",
) -> Path:
    """Create online SQLite backups and write a verification manifest.

    All files are read at a common point. A concurrent commit during
    acquisition restarts that step before any database file is written.
    It is tried for up to a minute while files change, and three times, about
    five seconds in total, while one is locked. If that fails, pause writers
    and retry in an empty directory.

    Parameters
    ----------
    databases : list[DatabaseSpec]
        Named SQLite database files to back up.
    backup_root : Path
        Directory that will receive one backup file per role and the manifest.
    reason : str
        Operational reason such as ``predeploy`` or ``premigration``.

    Returns
    -------
    Path
        Path to the written manifest.

    Raises
    ------
    BackupError
        If any database cannot be backed up or verified.
    """
    if not databases:
        raise BackupError("at least one database is required")

    backup_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if (backup_root / MANIFEST_NAME).exists():
        raise BackupError(f"backup manifest already exists: {backup_root / MANIFEST_NAME}")
    sources = _backup_sources(databases, backup_root)
    with (
        _sqlite_errors("sqlite integrity check could not obtain a common snapshot of all sources"),
        read_snapshots(sources.values()) as readers,
    ):
        for path, reader in readers.items():
            integrity = str(next(reader.execute("PRAGMA integrity_check"))[0])
            _require_result(integrity, "ok", f"source database failed integrity check: {path}")
        entries = tuple(
            _backup_one(role, path, backup_root, readers[path]) for role, path in sources.items()
        )

    manifest = BackupManifest(
        created_at=_utc_timestamp(),
        host=socket.gethostname(),
        reason=reason,
        entries=entries,
    )
    manifest_path = backup_root / MANIFEST_NAME
    _write_manifest_atomic(manifest_path, manifest)
    verify_backup_manifest(manifest_path)
    return manifest_path


def verify_backup_manifest(manifest_path: Path) -> None:
    """Verify every backup referenced by a manifest.

    Parameters
    ----------
    manifest_path : Path
        Path to the JSON manifest created by :func:`create_sqlite_backups`.

    Raises
    ------
    BackupError
        If the manifest is invalid, a file is missing, a checksum differs, or
        SQLite integrity checking does not return ``ok``.
    """
    manifest = _read_manifest(manifest_path)
    if manifest["schema_version"] != MANIFEST_SCHEMA_VERSION:
        raise BackupError("unsupported backup manifest schema")
    if not manifest["entries"]:
        raise BackupError("backup manifest has no entries")
    for entry in manifest["entries"]:
        backup_path = Path(entry["backup_path"])
        if not backup_path.exists():
            raise BackupError(f"backup file missing for {entry['role']}: {backup_path}")
        actual_size = backup_path.stat().st_size
        if actual_size != entry["size_bytes"]:
            raise BackupError(f"backup size mismatch for {entry['role']}")
        actual_sha = sha256_file(backup_path)
        if actual_sha != entry["sha256"]:
            raise BackupError(f"backup checksum mismatch for {entry['role']}")
        _require_integrity(backup_path, f"sqlite integrity check failed for {entry['role']}")


def restore_sqlite_backups(
    manifest_path: Path,
    targets: list[DatabaseSpec],
    *,
    replace: bool = False,
) -> None:
    """Restore manifest entries into explicit target database files.

    Parameters
    ----------
    manifest_path : Path
        Verified backup manifest.
    targets : list[DatabaseSpec]
        Explicit ``role=target.db`` destinations. Every manifest role must have
        one target so restore drills cannot silently skip an auth or billing DB.
    replace : bool
        Whether existing target files may be atomically replaced.

    Raises
    ------
    BackupError
        If verification fails, target roles are incomplete, or an existing
        target would be overwritten without ``replace``.
    """
    verify_backup_manifest(manifest_path)
    manifest = _read_manifest(manifest_path)
    target_map = _target_map(targets)

    for entry in manifest["entries"]:
        role = entry["role"]
        if role not in target_map:
            raise BackupError(f"restore target missing for database role: {role}")

    for entry in manifest["entries"]:
        role = entry["role"]
        backup_path = Path(entry["backup_path"])
        target_path = target_map[role]
        if target_path.exists() and not replace:
            raise BackupError(f"restore target already exists for {role}: {target_path}")
        _restore_one(backup_path, target_path)
        _restore_journal_mode(target_path, entry.get("journal_mode", "delete"))


def sha256_file(path: Path) -> str:
    """Return the SHA-256 digest for a file."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


@contextmanager
def _sqlite_errors(message: str) -> Iterator[None]:
    """Translate driver errors and absent mandatory PRAGMA rows at the operator boundary."""
    try:
        yield
    except (sqlite3.Error, StopIteration) as exc:
        raise BackupError(message) from exc


def _require_result(actual: str, expected: str, message: str) -> str:
    """Require an explicit SQLite acknowledgement before proceeding."""
    if actual != expected:
        raise BackupError(f"{message}: {actual}")
    return actual


def _read_integrity(
    path: Path,
    *,
    staging: bool = False,
) -> str:
    """Read one mandatory result without creating a missing database.

    Some SQLite builds omit CHECK constraints on read-only files. Only our
    disposable staging copies may be opened read-write, with SQL writes disabled.
    """
    uri = path.resolve().as_uri() + "?mode=rw" if staging else _readonly_uri(path)
    with (
        _sqlite_errors(f"sqlite integrity check could not open {path}"),
        closing(sqlite3.connect(uri, uri=True)) as conn,
    ):
        conn.execute("PRAGMA query_only=ON")
        return str(next(conn.execute("PRAGMA integrity_check"))[0])


def sqlite_integrity_check(path: Path) -> str:
    """Return SQLite's first integrity result without write access to the source."""
    return _read_integrity(path)


def staging_integrity_check(path: Path) -> str:
    """Check a disposable staging database, including constraints on stored rows."""
    return _read_integrity(path, staging=True)


def _require_integrity(path: Path, message: str) -> str:
    """Reject a readable but inconsistent database at any publication boundary."""
    return _require_result(sqlite_integrity_check(path), "ok", message)


def _backup_sources(databases: list[DatabaseSpec], root: Path) -> dict[str, Path]:
    """Validate every source and destination before publishing the first member."""
    sources: dict[str, Path] = {}
    for database in databases:
        role = database.role
        if role in sources:
            raise BackupError(f"duplicate database role: {role}")
        source = database.path.expanduser().resolve()
        if not source.is_file():
            raise BackupError(f"source database does not exist: {source}")
        target = (root / f"{role}.sqlite3").resolve()
        if source == target:
            raise BackupError("backup target cannot be the source database")
        if target.exists():
            raise BackupError(f"backup file already exists for {role}: {target}")
        sources[role] = source
    return sources


def _backup_one(
    role: str, source: Path, backup_root: Path, reader: sqlite3.Connection
) -> BackupEntry:
    """Copy the pinned source and record its integrity result and journal mode."""
    journal_mode = str(next(reader.execute("PRAGMA journal_mode"))[0]).lower()
    backup_path = (backup_root / f"{role}.sqlite3").resolve()
    _sqlite_backup(reader, source, backup_path)
    integrity = _require_integrity(backup_path, f"backup failed integrity check for {role}")
    return BackupEntry(
        role=role,
        source_path=source,
        backup_path=backup_path,
        size_bytes=backup_path.stat().st_size,
        sha256=sha256_file(backup_path),
        integrity_check=integrity,
        journal_mode=journal_mode,
    )


def _restore_one(backup_path: Path, target_path: Path) -> None:
    """Restore the snapshot to the target and check the restored database for corruption."""
    target_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (
        _sqlite_errors(f"sqlite backup failed from {backup_path} to {target_path}"),
        closing(sqlite3.connect(_readonly_uri(backup_path), uri=True)) as reader,
    ):
        _sqlite_backup(reader, backup_path, target_path)
    _require_integrity(target_path, f"restored database failed integrity check: {target_path}")


def _restore_journal_mode(target: Path, journal_mode: str) -> None:
    """Give a restored database back the WAL mode its source used; other modes stay as written."""
    if journal_mode != "wal":
        return
    message = f"restored database could not return to WAL mode: {target}"
    with _sqlite_errors(message), closing(sqlite3.connect(target)) as conn:
        mode = str(next(conn.execute("PRAGMA journal_mode=WAL"))[0]).lower()
        _require_result(mode, "wal", message)


def _unlink_sqlite_sidecars(path: Path) -> None:
    """Remove any SQLite WAL, shared-memory, or rollback journal sidecars beside ``path``."""
    for suffix in ("-wal", "-shm", "-journal"):
        path.with_name(f"{path.name}{suffix}").unlink(missing_ok=True)


def _sqlite_backup(src: sqlite3.Connection, source: Path, target: Path) -> None:
    """Copy a read-only source via SQLite and check the temporary snapshot before replacement."""
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.tmp")
    if temporary.exists():
        temporary.unlink()
    _unlink_sqlite_sidecars(temporary)
    try:
        with (
            _sqlite_errors(f"sqlite backup failed from {source} to {target}"),
            closing(sqlite3.connect(temporary)) as dst,
        ):
            src.backup(dst)
            dst.execute("PRAGMA journal_mode=DELETE")
            dst.commit()
            # Validate the actual snapshot before touching any existing target or sidecars.
            result = str(next(dst.execute("PRAGMA integrity_check"))[0])
            _require_result(result, "ok", "snapshot failed integrity check")
        _unlink_sqlite_sidecars(temporary)
        temporary.chmod(0o600)
        _unlink_sqlite_sidecars(target)
        temporary.replace(target)
        _unlink_sqlite_sidecars(target)
        target.chmod(0o600)
    except BackupError, OSError:
        temporary.unlink(missing_ok=True)
        _unlink_sqlite_sidecars(temporary)
        raise


def _target_map(targets: list[DatabaseSpec]) -> dict[str, Path]:
    """Resolve target paths by database role and reject duplicate roles."""
    target_by_role: dict[str, Path] = {}
    for target in targets:
        if target.role in target_by_role:
            raise BackupError(f"duplicate restore target role: {target.role}")
        target_by_role[target.role] = target.path.expanduser().resolve()
    return target_by_role


def _write_manifest_atomic(path: Path, manifest: BackupManifest) -> None:
    """Replace the manifest atomically with an owner-only JSON file."""
    temporary = path.with_name(f".{path.name}.tmp")
    temporary.write_text(json.dumps(manifest.to_json(), indent=2, sort_keys=True) + "\n")
    temporary.chmod(0o600)
    temporary.replace(path)
    path.chmod(0o600)


def _read_manifest(path: Path) -> BackupManifestJson:
    """Decode the backup manifest and validate its structure before returning it."""
    try:
        raw = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise BackupError(f"backup manifest is not readable JSON: {path}") from exc
    _validate_manifest_shape(raw)
    return cast(BackupManifestJson, raw)


def _validate_manifest_shape(raw: Any) -> None:
    """Check the manifest fields and validate each database entry."""
    if not isinstance(raw, dict):
        raise BackupError("backup manifest must be a JSON object")
    if not isinstance(raw.get("schema_version"), int):
        raise BackupError("backup manifest schema_version must be an integer")
    if not isinstance(raw.get("created_at"), str):
        raise BackupError("backup manifest created_at must be a string")
    if not isinstance(raw.get("host"), str):
        raise BackupError("backup manifest host must be a string")
    if not isinstance(raw.get("reason"), str):
        raise BackupError("backup manifest reason must be a string")
    entries = raw.get("entries")
    if not isinstance(entries, list):
        raise BackupError("backup manifest entries must be a list")
    for entry in entries:
        _validate_entry_shape(entry)


def _validate_entry_shape(raw: Any) -> None:
    """Check the required fields and journal mode of one manifest entry."""
    if not isinstance(raw, dict):
        raise BackupError("backup manifest entry must be a JSON object")
    for key in ("role", "source_path", "backup_path", "sha256", "integrity_check"):
        if not isinstance(raw.get(key), str):
            raise BackupError(f"backup manifest entry {key} must be a string")
    if not isinstance(raw.get("size_bytes"), int):
        raise BackupError("backup manifest entry size_bytes must be an integer")
    mode = raw.get("journal_mode", "delete")
    if not isinstance(mode, str) or mode not in _JOURNAL_MODES:
        raise BackupError("backup manifest entry journal_mode must be a SQLite journal mode")


def _readonly_uri(path: Path) -> str:
    """Build a SQLite URI that opens the resolved database path in read-only mode."""
    return path.resolve().as_uri() + "?mode=ro"


def _utc_timestamp() -> str:
    """Return the current UTC time to the second with a trailing Z."""
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
