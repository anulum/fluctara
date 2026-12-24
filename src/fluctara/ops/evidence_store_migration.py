# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence Store Migration Operations
"""No-loss SQLite to PostgreSQL/Timescale frame-store cutover operations."""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, delete, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from fluctara.contracts.frames import FrameEnvelope, parse_frame
from fluctara.db import field_seal
from fluctara.db.models import (
    EvidenceFrameKeyRecord,
    EvidenceFrameRecord,
    EvidenceMigrationRecord,
)
from fluctara.evidence.store import EvidenceFrameStore, EvidenceIntegrityError
from fluctara.ops.sqlite_backup import DatabaseSpec, create_sqlite_backups

_MIGRATION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_RECEIPT_SCHEMA = "fluctara.evidence-store-migration.v1"


class EvidenceMigrationError(RuntimeError):
    """Evidence-store cutover could not prove a no-loss result."""


@dataclass(frozen=True)
class MigrationReceipt:
    """Credential-free result of one evidence-store cutover attempt."""

    migration_id: str
    source_fingerprint: str
    source_rows: int
    imported_rows: int
    source_sha256: str
    target_sha256: str
    state: str
    timescale_enabled: bool
    backup_manifest: Path | None
    started_at: datetime
    completed_at: datetime

    def to_json(self) -> dict[str, Any]:
        """Return the durable receipt projection without connection details."""
        return {
            "schema": _RECEIPT_SCHEMA,
            "migration_id": self.migration_id,
            "source_fingerprint": self.source_fingerprint,
            "source_rows": self.source_rows,
            "imported_rows": self.imported_rows,
            "source_sha256": self.source_sha256,
            "target_sha256": self.target_sha256,
            "state": self.state,
            "timescale_enabled": self.timescale_enabled,
            "backup_manifest": str(self.backup_manifest) if self.backup_manifest else None,
            "started_at": self.started_at.isoformat(),
            "completed_at": self.completed_at.isoformat(),
        }


@dataclass(frozen=True)
class RollbackReceipt:
    """Result of removing rows introduced solely by one migration."""

    migration_id: str
    removed_rows: int
    rolled_back_at: datetime

    def to_json(self) -> dict[str, Any]:
        """Return the rollback receipt projection."""
        return {
            "schema": "fluctara.evidence-store-rollback.v1",
            "migration_id": self.migration_id,
            "removed_rows": self.removed_rows,
            "rolled_back_at": self.rolled_back_at.isoformat(),
        }


@dataclass(frozen=True)
class _SnapshotFrame:
    """Pair a decoded frame with its owner, tenant, receipt time and payload digest."""

    owner_id: str
    tenant_id: str | None
    received_at: datetime
    frame: FrameEnvelope
    payload_sha256: str


@dataclass(frozen=True)
class _Snapshot:
    """Keep the ordered frames together with the digest used to compare stores."""

    frames: tuple[_SnapshotFrame, ...]
    sha256: str


def migrate_evidence_store(
    source_url: str,
    target_url: str,
    migration_id: str,
    *,
    backup_root: Path | None = None,
    require_timescale: bool = False,
) -> MigrationReceipt:
    """Copy a frozen frame-store snapshot and prove exact target parity.

    The source remains authoritative throughout. A SQLite source is first
    backed up through the online backup API. The target Alembic chain is then
    upgraded, optional Timescale hypertable support is verified/configured, and
    every source row is revalidated and inserted idempotently. A second source
    snapshot must equal the first before the receipt becomes ``complete``;
    concurrent source writes therefore fail closed instead of creating an
    ambiguous dual-write interval.

    Parameters
    ----------
    source_url : str
        SQLAlchemy URLs supplied through protected environment variables by the
        CLI. They are never included in receipts.
    target_url : str
        SQLAlchemy URLs supplied through protected environment variables by the
        CLI. They are never included in receipts.
    migration_id : str
        Stable operator identifier for this one cutover attempt.
    backup_root : Path | None
        Append-only backup directory, required for a file-backed SQLite source.
    require_timescale : bool
        Fail unless the target is PostgreSQL with the TimescaleDB extension.

    Returns
    -------
    MigrationReceipt
        Receipt describing the evidence transferred to the destination.

    Raises
    ------
    EvidenceMigrationError
        The migration endpoints or transferred evidence fail validation.
    """
    identifier = _validate_migration_id(migration_id)
    source_fingerprint = _database_fingerprint(source_url)
    if source_fingerprint == _database_fingerprint(target_url):
        raise EvidenceMigrationError("source and target database fingerprints are identical")
    backup_manifest = _backup_sqlite_source(source_url, backup_root, identifier)
    upgrade_database(target_url)
    source_engine = create_engine(source_url, pool_pre_ping=True)
    target_engine = create_engine(target_url, pool_pre_ping=True)
    try:
        timescale_enabled = configure_timescale(target_engine, required=require_timescale)
        with Session(source_engine) as source, Session(target_engine) as target:
            return _migrate_sessions(
                source,
                target,
                identifier,
                source_fingerprint,
                timescale_enabled,
                backup_manifest,
            )
    finally:
        source_engine.dispose()
        target_engine.dispose()


def rollback_evidence_migration(target_url: str, migration_id: str) -> RollbackReceipt:
    """Remove only rows first introduced by one completed/failed migration."""
    engine = create_engine(target_url, pool_pre_ping=True)
    try:
        with Session(engine) as session:
            return rollback_evidence_migration_session(session, migration_id)
    finally:
        engine.dispose()


def rollback_evidence_migration_session(
    session: Session,
    migration_id: str,
) -> RollbackReceipt:
    """Rollback a migration through an existing target session."""
    identifier = _validate_migration_id(migration_id)
    receipt = session.get(EvidenceMigrationRecord, identifier)
    if receipt is None:
        raise EvidenceMigrationError("migration receipt does not exist")
    if receipt.state == "rolled_back":
        return RollbackReceipt(
            migration_id=identifier,
            removed_rows=0,
            rolled_back_at=_utc(receipt.rolled_back_at or datetime.now(UTC)),
        )
    rows = session.scalars(
        select(EvidenceFrameRecord).where(EvidenceFrameRecord.migration_id == identifier)
    ).all()
    identities = {(row.owner_id, row.tenant_scope, row.frame_id) for row in rows}
    session.execute(
        delete(EvidenceFrameRecord).where(EvidenceFrameRecord.migration_id == identifier)
    )
    for owner_id, tenant_scope, frame_id in identities:
        key = session.scalar(
            select(EvidenceFrameKeyRecord).where(
                EvidenceFrameKeyRecord.owner_id == owner_id,
                EvidenceFrameKeyRecord.tenant_scope == tenant_scope,
                EvidenceFrameKeyRecord.frame_id == frame_id,
            )
        )
        if key is not None:
            session.delete(key)
    rolled_back_at = datetime.now(UTC)
    receipt.state = "rolled_back"
    receipt.rolled_back_at = rolled_back_at
    try:
        session.commit()
    except Exception:
        session.rollback()
        raise
    return RollbackReceipt(identifier, len(rows), rolled_back_at)


def upgrade_database(database_url: str) -> None:
    """Apply the repository Alembic chain to one explicitly selected database."""
    repo_root = Path(__file__).resolve().parents[3]
    config = Config(str(repo_root / "alembic.ini"))
    config.set_main_option("script_location", str(repo_root / "src/fluctara/db/migrations"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    config.attributes["fluctara_explicit_database_url"] = database_url
    command.upgrade(config, "head")


def configure_timescale(engine: Engine, *, required: bool = False) -> bool:
    """Convert the frame table to a one-day-chunk Timescale hypertable.

    Extension installation is deliberately outside this function because it
    normally requires elevated provider authority. Plain PostgreSQL remains a
    supported compatibility target unless ``required`` is true.
    """
    if engine.dialect.name != "postgresql":
        if required:
            raise EvidenceMigrationError("TimescaleDB requires a PostgreSQL target")
        return False
    with engine.begin() as connection:
        installed = bool(
            connection.scalar(
                text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname='timescaledb')")
            )
        )
        if not installed:
            if required:
                raise EvidenceMigrationError("TimescaleDB extension is not installed")
            return False
        connection.execute(
            text(
                "SELECT create_hypertable('evidence_frames', 'received_at', "
                "if_not_exists => TRUE, migrate_data => TRUE)"
            )
        )
        connection.execute(
            text("SELECT set_chunk_time_interval('evidence_frames', INTERVAL '1 day')")
        )
    return True


def _migrate_sessions(
    source: Session,
    target: Session,
    migration_id: str,
    source_fingerprint: str,
    timescale_enabled: bool,
    backup_manifest: Path | None,
) -> MigrationReceipt:
    """Copy and verify one migration, removing its imports if verification fails."""
    started_at = datetime.now(UTC)
    initial = _snapshot(source)
    source.rollback()
    existing = target.get(EvidenceMigrationRecord, migration_id)
    if existing is not None:
        raise EvidenceMigrationError("migration ID has already been used")
    receipt = EvidenceMigrationRecord(
        migration_id=migration_id,
        source_fingerprint=source_fingerprint,
        source_rows=len(initial.frames),
        imported_rows=0,
        source_sha256=initial.sha256,
        target_sha256=None,
        state="copying",
        started_at=started_at,
        completed_at=None,
        rolled_back_at=None,
    )
    target.add(receipt)
    target.commit()
    imported = 0
    store = EvidenceFrameStore(target)
    try:
        for item in initial.frames:
            stored = store.ingest(
                item.owner_id,
                item.frame,
                tenant_id=item.tenant_id,
                received_at=item.received_at,
                migration_id=migration_id,
            )
            if stored.migration_id == migration_id:
                imported += 1
        final_source = _snapshot(source)
        if final_source.sha256 != initial.sha256 or len(final_source.frames) != len(initial.frames):
            raise EvidenceMigrationError("source changed during cutover; no receipt issued")
        target_snapshot = _snapshot_for_identities(target, initial.frames)
        if (
            len(target_snapshot.frames) != len(initial.frames)
            or target_snapshot.sha256 != initial.sha256
        ):
            raise EvidenceMigrationError("target row count or digest differs from source")
        durable = target.get(EvidenceMigrationRecord, migration_id)
        if durable is None:
            raise EvidenceMigrationError("migration receipt disappeared during cutover")
        completed_at = datetime.now(UTC)
        durable.imported_rows = imported
        durable.target_sha256 = target_snapshot.sha256
        durable.state = "complete"
        durable.completed_at = completed_at
        target.commit()
        return MigrationReceipt(
            migration_id=migration_id,
            source_fingerprint=source_fingerprint,
            source_rows=len(initial.frames),
            imported_rows=imported,
            source_sha256=initial.sha256,
            target_sha256=target_snapshot.sha256,
            state="complete",
            timescale_enabled=timescale_enabled,
            backup_manifest=backup_manifest,
            started_at=started_at,
            completed_at=completed_at,
        )
    except Exception:
        target.rollback()
        _mark_failed_and_remove_imports(target, migration_id)
        raise


def _mark_failed_and_remove_imports(session: Session, migration_id: str) -> None:
    """Delete rows attributed to this migration and record its failure on the target."""
    rows = session.scalars(
        select(EvidenceFrameRecord).where(EvidenceFrameRecord.migration_id == migration_id)
    ).all()
    identities = {(row.owner_id, row.tenant_scope, row.frame_id) for row in rows}
    session.execute(
        delete(EvidenceFrameRecord).where(EvidenceFrameRecord.migration_id == migration_id)
    )
    for owner_id, tenant_scope, frame_id in identities:
        session.execute(
            delete(EvidenceFrameKeyRecord).where(
                EvidenceFrameKeyRecord.owner_id == owner_id,
                EvidenceFrameKeyRecord.tenant_scope == tenant_scope,
                EvidenceFrameKeyRecord.frame_id == frame_id,
            )
        )
    receipt = session.get(EvidenceMigrationRecord, migration_id)
    if receipt is not None:
        receipt.state = "failed"
        receipt.completed_at = datetime.now(UTC)
    session.commit()


def _snapshot(session: Session) -> _Snapshot:
    """Check the correspondence between source keys and payload rows before decoding."""
    rows = session.scalars(
        select(EvidenceFrameRecord).order_by(
            EvidenceFrameRecord.owner_id,
            EvidenceFrameRecord.tenant_scope,
            EvidenceFrameRecord.frame_id,
        )
    ).all()
    keys = session.scalars(select(EvidenceFrameKeyRecord)).all()
    key_by_identity = {(key.owner_id, key.tenant_scope, key.frame_id): key for key in keys}
    if len(keys) != len(rows) or len(key_by_identity) != len(keys):
        raise EvidenceIntegrityError("source frame key and payload counts disagree")
    for row in rows:
        key = key_by_identity.get((row.owner_id, row.tenant_scope, row.frame_id))
        if (
            key is None
            or _utc(key.received_at) != _utc(row.received_at)
            or key.payload_sha256 != row.payload_sha256
        ):
            raise EvidenceIntegrityError("source frame key disagrees with payload row")
    return _snapshot_rows(rows)


def _snapshot_for_identities(
    session: Session,
    source_frames: tuple[_SnapshotFrame, ...],
) -> _Snapshot:
    """Read the target frames selected by the source owner, tenant and frame identities."""
    frames: list[_SnapshotFrame] = []
    store = EvidenceFrameStore(session)
    for item in source_frames:
        stored = store.get(item.owner_id, item.frame.frame_id, tenant_id=item.tenant_id)
        if stored is not None:
            frames.append(
                _SnapshotFrame(
                    owner_id=stored.owner_id,
                    tenant_id=stored.tenant_id,
                    received_at=stored.received_at,
                    frame=stored.frame,
                    payload_sha256=stored.payload_sha256,
                )
            )
    return _snapshot_frames(tuple(frames))


def _snapshot_rows(rows: Sequence[EvidenceFrameRecord]) -> _Snapshot:
    """Unseal each payload and verify its digest and identifying fields against the row."""
    frames: list[_SnapshotFrame] = []
    for row in rows:
        plaintext = field_seal.unseal(row.payload_json)
        digest = hashlib.sha256(plaintext.encode("utf-8")).hexdigest()
        if digest != row.payload_sha256:
            raise EvidenceIntegrityError("source frame payload digest mismatch")
        frame = parse_frame(plaintext)
        if (
            frame.frame_id != row.frame_id
            or frame.stream_id != row.stream_id
            or frame.frame_type != row.frame_type
            or frame.source.source_id != row.source_id
            or frame.privacy_class.value != row.privacy_class
            or frame.time.role.value != row.time_role
            or frame.time.origin.value != row.time_origin
            or frame.time.domain_id != row.time_domain_id
            or frame.time.epoch_id != row.time_epoch_id
            or str(frame.time.ticks) != row.time_ticks
        ):
            raise EvidenceIntegrityError("source frame indexed provenance disagrees with payload")
        frames.append(
            _SnapshotFrame(
                owner_id=row.owner_id,
                tenant_id=row.tenant_scope or None,
                received_at=_utc(row.received_at),
                frame=frame,
                payload_sha256=digest,
            )
        )
    return _snapshot_frames(tuple(frames))


def _snapshot_frames(frames: tuple[_SnapshotFrame, ...]) -> _Snapshot:
    """Order frames by owner, tenant and frame ID before computing the snapshot digest."""
    ordered = tuple(
        sorted(frames, key=lambda item: (item.owner_id, item.tenant_id or "", item.frame.frame_id))
    )
    manifest = [
        {
            "owner_id": item.owner_id,
            "tenant_id": item.tenant_id,
            "frame_id": item.frame.frame_id,
            "received_at": item.received_at.isoformat(),
            "payload_sha256": item.payload_sha256,
        }
        for item in ordered
    ]
    digest = hashlib.sha256(
        json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return _Snapshot(ordered, digest)


def _backup_sqlite_source(
    source_url: str,
    backup_root: Path | None,
    migration_id: str,
) -> Path | None:
    """Back up a file-backed SQLite source before switching evidence stores."""
    url = make_url(source_url)
    database = url.database
    if url.get_backend_name() != "sqlite" or database is None or database in ("", ":memory:"):
        return None
    if backup_root is None:
        raise EvidenceMigrationError("file-backed SQLite migration requires --backup-root")
    database_path = Path(database)
    return create_sqlite_backups(
        [DatabaseSpec(role="evidence-store", path=database_path)],
        backup_root,
        reason=f"evidence-cutover:{migration_id}",
    )


def _database_fingerprint(database_url: str) -> str:
    """Hash the database location and driver without including credentials or query options."""
    url = make_url(database_url)
    identity = {
        "backend": url.get_backend_name(),
        "driver": url.get_driver_name(),
        "host": url.host,
        "port": url.port,
        "database": url.database,
    }
    return hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _validate_migration_id(value: str) -> str:
    """Require a migration identifier of one to 128 characters from the permitted set."""
    if _MIGRATION_ID.fullmatch(value) is None:
        raise ValueError("migration_id must be 1-128 safe identifier characters")
    return value


def _utc(value: datetime) -> datetime:
    """Treat naive database timestamps as UTC and convert aware values to UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


__all__ = [
    "EvidenceMigrationError",
    "MigrationReceipt",
    "RollbackReceipt",
    "configure_timescale",
    "migrate_evidence_store",
    "rollback_evidence_migration",
    "rollback_evidence_migration_session",
    "upgrade_database",
]
