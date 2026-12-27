# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence Store Migration Integration Tests
"""Real CLI, Alembic, backup, cutover and rollback tests on SQLite files."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from sqlalchemy import create_engine, event, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fluctara.cli import main
from fluctara.contracts.frames import FrameEnvelope, parse_frame
from fluctara.db import engine as db_engine
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import (
    EvidenceFrameKeyRecord,
    EvidenceFrameRecord,
    EvidenceMigrationRecord,
)
from fluctara.evidence.store import EvidenceFrameStore, EvidenceIntegrityError
from fluctara.ops.evidence_store_migration import (
    EvidenceMigrationError,
    migrate_evidence_store,
    rollback_evidence_migration,
    upgrade_database,
)
from fluctara.ops.sqlite_backup import verify_backup_manifest
from tests.alembic_support import alembic_config
from tests.migration_support import REVERSIBLE_HEAD


def _examples() -> list[FrameEnvelope]:
    path = Path(__file__).parents[1] / "fixtures/frame_contract_v1_examples.json"
    return [parse_frame(item) for item in json.loads(path.read_text(encoding="utf-8"))]


def _url(path: Path) -> str:
    return sqlite_url_for_path(path)


def _seed(path: Path, owner_id: str = "owner-a") -> None:
    upgrade_database(_url(path))
    engine = create_engine(_url(path))
    try:
        with Session(engine) as session:
            store = EvidenceFrameStore(session)
            base = datetime(2026, 8, 1, tzinfo=UTC)
            for index, frame in enumerate(_examples()):
                store.ingest(
                    owner_id,
                    frame,
                    tenant_id="tenant-a",
                    received_at=base + timedelta(seconds=index),
                )
    finally:
        engine.dispose()


def _count(path: Path, owner_id: str = "owner-a") -> int:
    engine = create_engine(_url(path), pool_pre_ping=True)
    try:
        with Session(engine) as session:
            return EvidenceFrameStore(session).count(owner_id, tenant_id="tenant-a")
    finally:
        engine.dispose()


def test_cli_migrates_with_backup_receipt_export_and_rollback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The operator surface proves no loss and can roll back only imported rows."""

    source = tmp_path / "source.db"
    target = tmp_path / "target.db"
    backup = tmp_path / "backup"
    migration_receipt = tmp_path / "migration.json"
    export_receipt = tmp_path / "export.json"
    rollback_receipt = tmp_path / "rollback.json"
    _seed(source)

    monkeypatch.setenv("SOURCE_URL", _url(source))
    monkeypatch.setenv("TARGET_URL", _url(target))
    assert (
        main(
            [
                "ops",
                "evidence-migrate",
                "--migration-id",
                "ops001-cutover",
                "--source-url-env",
                "SOURCE_URL",
                "--target-url-env",
                "TARGET_URL",
                "--backup-root",
                str(backup),
                "--receipt",
                str(migration_receipt),
            ]
        )
        == 0
    )
    receipt = json.loads(migration_receipt.read_text(encoding="utf-8"))
    assert receipt["state"] == "complete"
    assert receipt["source_rows"] == 6
    assert receipt["imported_rows"] == 6
    assert receipt["source_sha256"] == receipt["target_sha256"]
    assert receipt["timescale_enabled"] is False
    assert migration_receipt.stat().st_mode & 0o777 == 0o600
    verify_backup_manifest(backup / "manifest.json")
    assert _count(source) == _count(target) == 6

    assert (
        main(
            [
                "ops",
                "evidence-migrate",
                "--migration-id",
                "ops001-cutover",
                "--source-url-env",
                "SOURCE_URL",
                "--target-url-env",
                "TARGET_URL",
                "--backup-root",
                str(tmp_path / "second-backup"),
                "--receipt",
                str(tmp_path / "second-migration.json"),
            ]
        )
        == 1
    )

    monkeypatch.setenv("EXPORT_URL", _url(target))
    assert (
        main(
            [
                "ops",
                "evidence-export",
                "--database-url-env",
                "EXPORT_URL",
                "--owner-id",
                "owner-a",
                "--tenant-id",
                "tenant-a",
                "--output",
                str(export_receipt),
            ]
        )
        == 0
    )
    exported = json.loads(export_receipt.read_text(encoding="utf-8"))
    assert exported["schema"] == "fluctara.evidence-frame-export.v1"
    assert len(exported["frames"]) == 6
    original_export = export_receipt.read_bytes()
    assert (
        main(
            [
                "ops",
                "evidence-export",
                "--database-url-env",
                "EXPORT_URL",
                "--owner-id",
                "owner-a",
                "--tenant-id",
                "tenant-a",
                "--output",
                str(export_receipt),
            ]
        )
        == 1
    )
    assert export_receipt.read_bytes() == original_export

    ranged_export_receipt = tmp_path / "ranged-export.json"
    assert (
        main(
            [
                "ops",
                "evidence-export",
                "--database-url-env",
                "EXPORT_URL",
                "--owner-id",
                "owner-a",
                "--tenant-id",
                "tenant-a",
                "--start",
                "2026-08-01T00:00:01+00:00",
                "--end",
                "2026-08-01T00:00:03+00:00",
                "--output",
                str(ranged_export_receipt),
            ]
        )
        == 0
    )
    ranged_export = json.loads(ranged_export_receipt.read_text(encoding="utf-8"))
    assert len(ranged_export["frames"]) == 2
    assert ranged_export["truncated"] is False

    assert (
        main(
            [
                "ops",
                "evidence-rollback",
                "--migration-id",
                "ops001-cutover",
                "--target-url-env",
                "TARGET_URL",
                "--receipt",
                str(rollback_receipt),
            ]
        )
        == 0
    )
    rollback = json.loads(rollback_receipt.read_text(encoding="utf-8"))
    assert rollback["removed_rows"] == 6
    assert _count(target) == 0
    assert _count(source) == 6

    second_rollback_receipt = tmp_path / "rollback-second.json"
    assert (
        main(
            [
                "ops",
                "evidence-rollback",
                "--migration-id",
                "ops001-cutover",
                "--target-url-env",
                "TARGET_URL",
                "--receipt",
                str(second_rollback_receipt),
            ]
        )
        == 0
    )
    assert json.loads(second_rollback_receipt.read_text(encoding="utf-8"))["removed_rows"] == 0


def test_preexisting_identical_target_row_survives_migration_rollback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Rollback preserves a matching row that existed before the migration."""

    source = tmp_path / "source.db"
    target = tmp_path / "target.db"
    _seed(source)
    upgrade_database(_url(target))
    engine = create_engine(_url(target))
    try:
        with Session(engine) as session:
            EvidenceFrameStore(session).ingest(
                "owner-a",
                _examples()[0],
                tenant_id="tenant-a",
                received_at=datetime(2026, 8, 1, tzinfo=UTC),
            )
    finally:
        engine.dispose()

    monkeypatch.setenv("SOURCE_URL", _url(source))
    monkeypatch.setenv("TARGET_URL", _url(target))
    receipt = tmp_path / "receipt.json"
    assert (
        main(
            [
                "ops",
                "evidence-migrate",
                "--migration-id",
                "preexisting",
                "--source-url-env",
                "SOURCE_URL",
                "--target-url-env",
                "TARGET_URL",
                "--backup-root",
                str(tmp_path / "backup"),
                "--receipt",
                str(receipt),
            ]
        )
        == 0
    )
    assert json.loads(receipt.read_text(encoding="utf-8"))["imported_rows"] == 5
    assert _count(target) == 6
    rollback = tmp_path / "rollback.json"
    assert (
        main(
            [
                "ops",
                "evidence-rollback",
                "--migration-id",
                "preexisting",
                "--target-url-env",
                "TARGET_URL",
                "--receipt",
                str(rollback),
            ]
        )
        == 0
    )
    assert json.loads(rollback.read_text(encoding="utf-8"))["removed_rows"] == 5
    assert _count(target) == 1


def test_cli_fails_closed_for_same_database_and_missing_timescale(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An in-place copy and a non-Timescale required target are rejected."""

    source = tmp_path / "source.db"
    _seed(source)
    monkeypatch.setenv("SOURCE_URL", _url(source))
    monkeypatch.setenv("TARGET_URL", _url(source))
    common = [
        "ops",
        "evidence-migrate",
        "--migration-id",
        "invalid",
        "--source-url-env",
        "SOURCE_URL",
        "--target-url-env",
        "TARGET_URL",
        "--backup-root",
        str(tmp_path / "backup"),
        "--receipt",
        str(tmp_path / "receipt.json"),
    ]
    assert main(common) == 1

    target = tmp_path / "target.db"
    monkeypatch.setenv("TARGET_URL", _url(target))
    assert main([*common, "--require-timescale"]) == 1
    assert _count(source) == 6

    missing_backup = [
        item for item in common if item not in {"--backup-root", str(tmp_path / "backup")}
    ]
    monkeypatch.setenv("TARGET_URL", _url(tmp_path / "missing-backup-target.db"))
    assert main(missing_backup) == 1

    invalid_id = common.copy()
    invalid_id[invalid_id.index("invalid")] = "invalid id"
    assert main(invalid_id) == 1


def test_target_mismatch_removes_only_attempt_rows_and_marks_failure(tmp_path: Path) -> None:
    """A parity mismatch fails the receipt and preserves pre-existing target state."""

    source = tmp_path / "source.db"
    target = tmp_path / "target.db"
    _seed(source)
    upgrade_database(_url(target))
    engine = create_engine(_url(target))
    try:
        with Session(engine) as session:
            EvidenceFrameStore(session).ingest(
                "owner-a",
                _examples()[0],
                tenant_id="tenant-a",
                received_at=datetime(2025, 1, 1, tzinfo=UTC),
            )
    finally:
        engine.dispose()

    with pytest.raises(EvidenceMigrationError, match="target row count or digest"):
        migrate_evidence_store(
            _url(source),
            _url(target),
            "mismatch",
            backup_root=tmp_path / "backup",
        )
    assert _count(target) == 1
    engine = create_engine(_url(target))
    try:
        with Session(engine) as session:
            receipt = session.scalar(
                select(EvidenceMigrationRecord).where(
                    EvidenceMigrationRecord.migration_id == "mismatch"
                )
            )
            assert receipt is not None
            assert receipt.state == "failed"
    finally:
        engine.dispose()


@pytest.mark.parametrize(
    ("corruption", "message"),
    [
        ("payload-without-key", "key and payload counts disagree"),
        ("key-metadata", "key disagrees with payload row"),
        ("payload-digest", "payload digest mismatch"),
        ("indexed-provenance", "indexed provenance disagrees with payload"),
    ],
)
def test_source_custody_corruption_fails_before_copy(
    tmp_path: Path,
    corruption: str,
    message: str,
) -> None:
    """Cutover rejects missing custody rows, altered keys and changed payload bytes."""

    source = tmp_path / "source.db"
    target = tmp_path / "target.db"
    _seed(source)
    engine = create_engine(_url(source))
    try:
        with Session(engine) as session:
            row = session.scalar(select(EvidenceFrameRecord))
            key = session.scalar(select(EvidenceFrameKeyRecord))
            assert row is not None
            assert key is not None
            if corruption == "payload-without-key":
                session.delete(row)
            elif corruption == "key-metadata":
                key.payload_sha256 = "f" * 64
            elif corruption == "payload-digest":
                row.payload_json = "{}"
            else:
                row.stream_id = "tampered-stream"
            session.commit()
    finally:
        engine.dispose()
    with pytest.raises(EvidenceIntegrityError, match=message):
        migrate_evidence_store(
            _url(source),
            _url(target),
            "corrupt-source",
            backup_root=tmp_path / "backup",
        )
    assert _count(target) == 0


def test_deleted_migration_receipt_fails_and_removes_imported_rows(tmp_path: Path) -> None:
    """Loss of the durable receipt during copy cannot produce an unreceipted target."""

    source = tmp_path / "source.db"
    target = tmp_path / "target.db"
    _seed(source)
    upgrade_database(_url(target))
    engine = create_engine(_url(target))
    try:
        with Session(engine) as session:
            session.execute(
                text(
                    "CREATE TRIGGER delete_migration_receipt "
                    "AFTER INSERT ON evidence_migrations "
                    "BEGIN DELETE FROM evidence_migrations "
                    "WHERE migration_id = NEW.migration_id; END"
                )
            )
            session.commit()
    finally:
        engine.dispose()
    with pytest.raises(EvidenceMigrationError, match="receipt disappeared"):
        migrate_evidence_store(
            _url(source),
            _url(target),
            "deleted-receipt",
            backup_root=tmp_path / "backup",
        )
    assert _count(target) == 0
    engine = create_engine(_url(target))
    try:
        with Session(engine) as session:
            assert session.get(EvidenceMigrationRecord, "deleted-receipt") is None
    finally:
        engine.dispose()


def test_rollback_database_rejection_preserves_rows_keys_and_receipt(tmp_path: Path) -> None:
    """A real rollback commit rejection restores every migration-owned record."""

    source = tmp_path / "source.db"
    target = tmp_path / "target.db"
    _seed(source)
    migrate_evidence_store(
        _url(source),
        _url(target),
        "rollback-rejected",
        backup_root=tmp_path / "backup",
    )
    engine = create_engine(_url(target))
    try:
        with Session(engine) as session:
            session.execute(
                text(
                    "CREATE TRIGGER reject_migration_rollback "
                    "BEFORE UPDATE OF state ON evidence_migrations "
                    "WHEN NEW.state = 'rolled_back' "
                    "BEGIN SELECT RAISE(ABORT, 'rollback rejected'); END"
                )
            )
            session.commit()
    finally:
        engine.dispose()
    with pytest.raises(IntegrityError, match="rollback rejected"):
        rollback_evidence_migration(_url(target), "rollback-rejected")
    assert _count(target) == 6
    engine = create_engine(_url(target))
    try:
        with Session(engine) as session:
            receipt = session.get(EvidenceMigrationRecord, "rollback-rejected")
            assert receipt is not None
            assert receipt.state == "complete"
            assert session.scalar(select(EvidenceFrameKeyRecord)) is not None
    finally:
        engine.dispose()


def test_rollback_removes_payload_when_its_key_is_already_missing(tmp_path: Path) -> None:
    """Rollback still removes migration payloads after idempotency-key corruption."""

    source = tmp_path / "source.db"
    target = tmp_path / "target.db"
    _seed(source)
    migrate_evidence_store(
        _url(source),
        _url(target),
        "missing-key",
        backup_root=tmp_path / "backup",
    )
    engine = create_engine(_url(target))
    try:
        with Session(engine) as session:
            key = session.scalar(select(EvidenceFrameKeyRecord))
            assert key is not None
            session.delete(key)
            session.commit()
    finally:
        engine.dispose()
    receipt = rollback_evidence_migration(_url(target), "missing-key")
    assert receipt.removed_rows == 6
    assert _count(target) == 0
    engine = create_engine(_url(target))
    try:
        with Session(engine) as session:
            assert session.scalar(select(EvidenceFrameKeyRecord)) is None
    finally:
        engine.dispose()


def test_rollback_rejects_unknown_migration(tmp_path: Path) -> None:
    """Rollback requires an existing durable migration receipt."""

    target = tmp_path / "target.db"
    upgrade_database(_url(target))
    with pytest.raises(EvidenceMigrationError, match="does not exist"):
        rollback_evidence_migration(_url(target), "absent")


def test_alembic_evidence_revision_upgrade_downgrade_reupgrade(tmp_path: Path) -> None:
    """The evidence schema can be rolled back and reapplied on a real database."""

    database = tmp_path / "round-trip.db"
    url = _url(database)
    config = alembic_config(url)
    command.upgrade(config, REVERSIBLE_HEAD)
    engine = create_engine(url)
    assert "evidence_frames" in inspect(engine).get_table_names()
    engine.dispose()

    command.downgrade(config, "f2a3b4c5d6e7")
    engine = create_engine(url)
    assert "evidence_frames" not in inspect(engine).get_table_names()
    engine.dispose()
    command.upgrade(config, "head")
    engine = create_engine(url)
    assert {
        "evidence_frames",
        "evidence_frame_keys",
        "evidence_migrations",
    }.issubset(inspect(engine).get_table_names())
    engine.dispose()


def test_sqlite_qualification_rate_and_indexed_query(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One thousand durable frames keep their processor budget, one commit each and the index.

    The time that passes is not judged: it is mostly the disk's, once per commit, so the
    number of commits is counted instead. The query is shown to use the index it is made for.
    """
    database = tmp_path / "rate.db"
    upgrade_database(_url(database))
    template = _examples()[3]
    # Restore the existing global handles after exercising the real public factory.
    # No engine, session, commit or successful response is replaced.
    monkeypatch.setattr(db_engine, "_engine", db_engine._engine)
    monkeypatch.setattr(db_engine, "_SessionLocal", db_engine._SessionLocal)
    db_engine.init_db(_url(database))
    engine = db_engine.get_engine()
    with engine.connect() as connection:
        assert connection.exec_driver_sql("PRAGMA journal_mode").scalar_one() == "wal"
        assert connection.exec_driver_sql("PRAGMA synchronous").scalar_one() == 2
    commits: list[object] = []
    queries: list[tuple[str, Any]] = []
    event.listen(engine, "commit", commits.append)
    started = time.thread_time()
    try:
        with db_engine.get_session() as session:
            assert session.expire_on_commit is False
            store = EvidenceFrameStore(session)
            base = datetime(2026, 8, 1, tzinfo=UTC)
            for index in range(1_000):
                frame = template.model_copy(update={"frame_id": f"rate-frame-{index:04d}"})
                store.ingest(
                    "rate-owner",
                    frame,
                    tenant_id="rate-tenant",
                    received_at=base + timedelta(microseconds=index),
                )
            inserted_at = time.thread_time()

            @event.listens_for(engine, "before_cursor_execute")
            def _note_query(
                _connection: object, _cursor: object, statement: str, parameters: Any, *_: object
            ) -> None:
                """Keep each statement of the listing with its parameters."""
                queries.append((statement, parameters))

            rows = store.list_frames(
                "rate-owner",
                tenant_id="rate-tenant",
                stream_id=template.stream_id,
                limit=1_000,
            )
            queried_at = time.thread_time()
        event.remove(engine, "before_cursor_execute", _note_query)
        [(statement, parameters)] = queries
        with engine.connect() as connection:
            plan = connection.exec_driver_sql(f"EXPLAIN QUERY PLAN {statement}", parameters).all()
    finally:
        engine.dispose()
    assert len(rows) == 1_000 and len(commits) == 1_000
    assert "USING INDEX ix_evidence_frame_owner_stream_time" in str(plan[0])
    assert inserted_at - started < 30
    assert queried_at - inserted_at < 5


def test_a_target_row_lost_during_cutover_refuses_the_migration_and_leaves_no_import(
    tmp_path: Path,
) -> None:
    """A row that disappears from the target while later rows are copied stops the cutover.

    The trigger deletes the first frame the migration inserts as soon as the second one
    arrives. Frames are copied in frame-identifier order, so the pair is taken from that
    order instead of from the order of the examples.
    """

    source = tmp_path / "source.db"
    target = tmp_path / "target.db"
    _seed(source)
    upgrade_database(_url(target))
    dropped_frame_id, trigger_frame_id = sorted(frame.frame_id for frame in _examples())[:2]
    engine = create_engine(_url(target))
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TRIGGER drop_earlier_migrated_frame "
                "AFTER INSERT ON evidence_frames "
                f"WHEN NEW.frame_id = '{trigger_frame_id}' "
                f"BEGIN DELETE FROM evidence_frames WHERE frame_id = '{dropped_frame_id}'; END;"
            )
    finally:
        engine.dispose()

    with pytest.raises(EvidenceIntegrityError, match="no matching payload row"):
        migrate_evidence_store(
            _url(source),
            _url(target),
            "dropped-target-row",
            backup_root=tmp_path / "backup",
        )
    assert _count(target) == 0
