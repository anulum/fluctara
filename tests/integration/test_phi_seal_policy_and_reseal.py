# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — PHI seal policy, bounded reseal and SQLite storage retirement tests
"""Verify PHI sealing at rest, bounded legacy reseal and honest SQLite storage retirement."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.contracts.self_tracking_results import (
    PeriodObservationCreate,
    StudyEventCreate,
)
from fluctara.contracts.self_tracking_study import (
    AdverseSeverity,
    EventKind,
    FrozenOutcomeRegistry,
    FrozenProgramme,
)
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.field_seal import SEALED_PAYLOAD_PREFIX
from fluctara.db.models import (
    Base,
    GenericStore,
    SelfTrackingEventRecord,
    SelfTrackingPeriodRecord,
)
from fluctara.db.phi_reseal import engine_seal_policies, sealed_engine_names
from fluctara.experiments.assignment import build_protocol
from fluctara.experiments.store import SelfTrackingStudyStore
from fluctara.intelligence.coach import BrainCoach, CoachingStyle
from fluctara.intelligence.coach_persistence import PersistedCoach
from fluctara.personalization.profile_store import UserPersonalizationStore
from fluctara.sessions.group import GroupRoomManager
from tests.unit.test_experiment_assignment import NOW as STUDY_NOW
from tests.unit.test_experiment_assignment import _request as _study_request

_TEST_PHI_KEY = "privacy-completeness-test-phi-key-0123456789"


_EXPLICIT_NON_PHI_ENGINES: frozenset[str] = frozenset(
    {
        "collab",
        "community",
        "content",
        "device_capability",
        "expansion",
        "gamification",
        "globalexp",
        "hub",
        "immersive",
        "marketplace",
        "mobile",
        "multitenant",
        "protocolgen",
        "sdk",
    }
)


@pytest.fixture
def orm_db(tmp_path: Path) -> Iterator[Session]:
    """Provide an isolated SQLAlchemy SQLite session with all ORM tables created."""
    engine = create_engine(sqlite_url_for_path(tmp_path / "orm.db"))
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    with factory() as session:
        yield session
    engine.dispose()


def test_every_persistent_engine_is_classified_and_phi_stores_seal_at_rest(
    orm_db: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every PersistentEngineMixin store is classified and PHI stores write AES-GCM ciphertext."""
    policies = engine_seal_policies()
    assert all(len(values) == 1 for values in policies.values())
    sealed = set(sealed_engine_names())
    unsealed = {name for name, vals in policies.items() if vals == frozenset({False})}
    assert unsealed == _EXPLICIT_NON_PHI_ENGINES, (
        f"Unexpected unsealed engines: {sorted(unsealed - _EXPLICIT_NON_PHI_ENGINES)}"
    )
    for required in (
        "intelligence_coach",
        "personalization",
        "coherencehealing",
        "group",
        "intelligence_adaptive",
        "intelligence_dose",
        "intelligence_optimizer",
        "intelligence_washout",
        "breath_resonance",
        "analytics",
        "datacollection",
        "profile_io",
        "clinicalvalidation",
        "clinicalcert",
        "visual_calibration_profiles",
        "i18n",
    ):
        assert required in sealed

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", _TEST_PHI_KEY)
    coach = PersistedCoach(BrainCoach(), orm_db)
    coach_session = coach.start("u-phi", CoachingStyle.SUPPORTIVE)
    coach.message(coach_session.session_id, "confidential anxiety journal", "", "u-phi")
    pers = UserPersonalizationStore(orm_db)
    pers.update_profile("u-phi", {"sensitivity_note": "confidential migraine trigger"})
    rooms = GroupRoomManager(orm_db)
    rooms.create_room("u-phi", protocol_id="confidential-theta-circle")

    rows = (
        orm_db.query(GenericStore)
        .filter(GenericStore.engine.in_(("intelligence_coach", "personalization", "group")))
        .all()
    )
    assert len(rows) >= 3
    for row in rows:
        assert row.data_json.startswith(SEALED_PAYLOAD_PREFIX), row.engine
        assert "confidential" not in row.data_json


def test_bounded_restartable_phi_reseal_migrates_legacy_generic_and_experiment_rows(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Historical plaintext rows across sealed stores and self-tracking tables seal cleanly."""
    from fluctara.cli import main as cli_main
    from fluctara.db.phi_reseal import ResealRefused, reseal_all_plaintext_phi

    # Verify zero mixed-policy engines across the entire package.
    policies = engine_seal_policies()
    assert all(len(v) == 1 for v in policies.values())
    assert {"intelligence_coach", "personalization", "group"} <= set(sealed_engine_names())

    app_db = tmp_path / "legacy_app.db"
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("FLUCTARA_PRODUCTION", raising=False)
    monkeypatch.setenv("FLUCTARA_DB_URL", sqlite_url_for_path(app_db))

    engine = create_engine(sqlite_url_for_path(app_db), connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    # Seed realistic pre-rollout plaintext rows with no PHI key set.
    with SessionLocal() as db:
        coach = PersistedCoach(BrainCoach(), db)
        coach_session = coach.start("owner-legacy", CoachingStyle.SUPPORTIVE)
        coach.message(coach_session.session_id, "legacy-coach-secret", "", "owner-legacy")
        UserPersonalizationStore(db).update_profile(
            "owner-legacy", {"sensitivity_note": "legacy-profile-secret"}
        )
        GroupRoomManager(db).create_room("owner-legacy", protocol_id="legacy-theta-circle")

        study_store = SelfTrackingStudyStore(db)
        protocol = build_protocol(
            study_id="study-legacy-reseal",
            request=_study_request(),
            programme_a=FrozenProgramme(
                programme_id="prog.a",
                version="1.0.0",
                name="Programme A",
                content_sha256="a" * 64,
                qualification_id="qualification.a",
                qualification_version=1,
                qualification_sha256="c" * 64,
            ),
            programme_b=FrozenProgramme(
                programme_id="prog.b",
                version="1.0.0",
                name="Programme B",
                content_sha256="b" * 64,
                qualification_id="qualification.b",
                qualification_version=1,
                qualification_sha256="d" * 64,
            ),
            outcome_registry=FrozenOutcomeRegistry(
                registry_id="registry.personal",
                revision=1,
                registry_sha256="e" * 64,
                primary_outcome_id="outcome.focus",
                primary_outcome_label="Focus",
                unit="{score}",
                direction="higher_better",
            ),
            created_at=STUDY_NOW,
        )
        created = study_store.create("owner-legacy", protocol)
        first_period = protocol.schedule[0].period_index
        study_store.record_observation(
            "owner-legacy",
            created.protocol.study_id,
            first_period,
            PeriodObservationCreate(
                protocol_sha256=created.protocol.protocol_sha256,
                adherence=0.0,
                missing_reason="legacy-experiment-secret",
            ),
        )
        study_store.add_event(
            "owner-legacy",
            created.protocol.study_id,
            StudyEventCreate(
                protocol_sha256=created.protocol.protocol_sha256,
                kind=EventKind.ADVERSE_EVENT,
                severity=AdverseSeverity.MILD,
                period_index=first_period,
                description="legacy-event-secret",
            ),
        )

    # Confirm all seeded rows are plaintext before enabling the key.
    with SessionLocal() as db:
        raw_generic = [r.data_json for r in db.query(GenericStore).all()]
        raw_periods = [
            r.observation_json
            for r in db.query(SelfTrackingPeriodRecord).all()
            if r.observation_json is not None
        ]
        raw_events = [r.event_json for r in db.query(SelfTrackingEventRecord).all()]
        assert raw_generic and all(not p.startswith(SEALED_PAYLOAD_PREFIX) for p in raw_generic)
        assert raw_periods and all(not p.startswith(SEALED_PAYLOAD_PREFIX) for p in raw_periods)
        assert raw_events and all(not p.startswith(SEALED_PAYLOAD_PREFIX) for p in raw_events)
        total_expected = len(raw_generic) + len(raw_periods) + len(raw_events)

        # Refuse apply when key is unset, and invalid max_batches.
        with pytest.raises(ResealRefused, match="FLUCTARA_PHI_ENCRYPTION_KEY"):
            reseal_all_plaintext_phi(db, apply=True)
        with pytest.raises(ResealRefused, match="max_batches"):
            reseal_all_plaintext_phi(db, apply=False, max_batches=0)

        # Dry run counts every eligible row without mutating any table.
        dry = reseal_all_plaintext_phi(db, apply=False, batch_size=1)
        assert dry.applied is False
        assert dry.plaintext_rows == total_expected
        assert dry.sealed_rows == 0
        assert dry.remaining_plaintext_rows == total_expected
        assert dry.completed is False

    # Enable key and execute bounded restartable migration via CLI + API.
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "legacy-reseal-key-0123456789abcdef")
    r1_path = tmp_path / "reseal-step1.json"
    assert (
        cli_main(
            [
                "ops",
                "phi-reseal",
                "--apply",
                "--batch-size",
                "1",
                "--max-batches",
                "2",
                "--receipt",
                str(r1_path),
            ]
        )
        == 0
    )
    step1 = json.loads(r1_path.read_text(encoding="utf-8"))
    assert step1["schema"] == "fluctara.phi-reseal-report.v2"
    assert step1["applied"] is True
    assert step1["batches_executed"] == 2
    assert step1["sealed_rows"] == 2
    assert step1["remaining_plaintext_rows"] == total_expected - 2
    assert step1["completed"] is False

    # Resume until complete.
    r2_path = tmp_path / "reseal-step2.json"
    assert (
        cli_main(
            [
                "ops",
                "phi-reseal",
                "--apply",
                "--batch-size",
                "2",
                "--receipt",
                str(r2_path),
            ]
        )
        == 0
    )
    step2 = json.loads(r2_path.read_text(encoding="utf-8"))
    assert step2["sealed_rows"] == total_expected - 2
    assert step2["remaining_plaintext_rows"] == 0
    assert step2["completed"] is True

    # Confirm zero raw plaintext remains on disk and every domain store reads back cleanly.
    with SessionLocal() as db:
        for g_row in db.query(GenericStore).all():
            assert g_row.data_json.startswith(SEALED_PAYLOAD_PREFIX)
            assert "legacy-" not in g_row.data_json
        for p_row in db.query(SelfTrackingPeriodRecord).all():
            if p_row.observation_json is not None:
                assert p_row.observation_json.startswith(SEALED_PAYLOAD_PREFIX)
                assert "legacy-experiment-secret" not in p_row.observation_json
        for e_row in db.query(SelfTrackingEventRecord).all():
            assert e_row.event_json.startswith(SEALED_PAYLOAD_PREFIX)
            assert "legacy-event-secret" not in e_row.event_json

        prof_read = UserPersonalizationStore(db).get_profile("owner-legacy")
        assert prof_read is not None and prof_read["sensitivity_note"] == "legacy-profile-secret"
        snap_after = SelfTrackingStudyStore(db).get("owner-legacy", "study-legacy-reseal")
        assert snap_after.observations[0].missing_reason == "legacy-experiment-secret"
        assert snap_after.events[0].description == "legacy-event-secret"

        # Idempotent third pass seals 0 rows.
        again = reseal_all_plaintext_phi(db, apply=True)
        assert (again.plaintext_rows, again.sealed_rows, again.remaining_plaintext_rows) == (
            0,
            0,
            0,
        )
        assert again.completed is True

    engine.dispose()


def test_phi_reseal_reports_wal_contention_vacuum_error_and_retires_sqlite_plaintext(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """SQLite checkpoint contention (reader/writer) and VACUUM errors are reported separately."""
    import sqlite3

    from sqlalchemy import create_engine as _sa_create_engine
    from sqlalchemy.orm import Session as _SaSession

    from fluctara.db.models import Base, GenericStore
    from fluctara.db.phi_reseal import (
        reseal_all_plaintext_phi,
        retire_sqlite_plaintext_copies,
        sealed_engine_names,
    )

    db_path = tmp_path / "wal_retire.db"
    marker = "SYNTHETIC_PLAINTEXT_WAL_RETIRE_MARKER_987654321"
    sealed_engine = sorted(sealed_engine_names())[0]
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("FLUCTARA_PRODUCTION", raising=False)

    bind = _sa_create_engine(sqlite_url_for_path(db_path))
    try:
        Base.metadata.create_all(bind)
        with closing(sqlite3.connect(db_path)) as raw, raw:
            raw.execute("PRAGMA journal_mode=WAL")
            raw.commit()

        with _SaSession(bind) as db:
            db.add(
                GenericStore(
                    engine=sealed_engine,
                    entity_type="note",
                    entity_id="wal-item-1",
                    user_id="u-wal",
                    data_json=json.dumps({"owner_id": "u-wal", "note": marker}),
                )
            )
            db.commit()

        marker_bytes = marker.encode("utf-8")
        wal_path = Path(f"{db_path}-wal")
        pre_bytes = db_path.read_bytes() + (wal_path.read_bytes() if wal_path.exists() else b"")
        assert marker_bytes in pre_bytes

        # 1. Active read snapshot blocks WAL truncation -> wal_checkpoint_busy=True, no vacuum err.
        reader = sqlite3.connect(db_path, isolation_level=None)
        try:
            reader.execute("BEGIN")
            assert reader.execute("SELECT COUNT(*) FROM generic_store").fetchone()[0] == 1

            monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "c" * 64)
            with _SaSession(bind) as db:
                blocked_report = reseal_all_plaintext_phi(db, apply=True, vacuum=True)
            assert blocked_report.plaintext_rows == 1
            assert blocked_report.sealed_rows == 1
            assert blocked_report.remaining_plaintext_rows == 0
            assert blocked_report.completed is True
            sr = blocked_report.storage_retirement
            assert sr is not None
            assert sr.wal_checkpoint_attempted is True
            assert sr.wal_checkpoint_truncated is False
            assert sr.wal_checkpoint_busy is True
            assert sr.vacuum_executed is False
            assert sr.vacuum_error is None
            assert "reader or writer" in sr.note
        finally:
            reader.execute("COMMIT")
            reader.close()

        # 2. Active write transaction (no external reader) ALSO reports generic contention honestly.
        writer = sqlite3.connect(db_path, isolation_level=None)
        try:
            writer.execute("BEGIN IMMEDIATE")
            writer_report = retire_sqlite_plaintext_copies(bind, vacuum=True)
            assert writer_report.wal_checkpoint_attempted is True
            assert writer_report.wal_checkpoint_truncated is False
            assert writer_report.wal_checkpoint_busy is True
            assert writer_report.vacuum_executed is False
            assert writer_report.vacuum_error is None
            assert "reader or writer" in writer_report.note
            assert "active sqlite reader" not in writer_report.note.lower()
        finally:
            writer.execute("ROLLBACK")
            writer.close()

        # 3. VACUUM failure is reported under vacuum_error without setting wal_checkpoint_busy=True.
        class _FakeCursor:
            def execute(self, sql: str) -> _FakeCursor:
                self._sql = sql
                if sql == "VACUUM":
                    raise sqlite3.OperationalError("disk full")
                return self

            def fetchone(self) -> tuple[Any, ...]:
                if self._sql == "PRAGMA journal_mode":
                    return ("wal",)
                return (0, 0, 0)

            def close(self) -> None:
                return None

        class _FakeConn:
            isolation_level: str | None = ""

            def cursor(self) -> _FakeCursor:
                return _FakeCursor()

            def close(self) -> None:
                return None

        class _FakeDialect:
            name = "sqlite"

        class _FakeBind:
            dialect = _FakeDialect()

            def raw_connection(self) -> _FakeConn:
                return _FakeConn()

        vac_err_report = retire_sqlite_plaintext_copies(_FakeBind(), vacuum=True)
        assert vac_err_report.wal_checkpoint_truncated is True
        assert vac_err_report.wal_checkpoint_busy is False
        assert vac_err_report.vacuum_executed is False
        assert vac_err_report.vacuum_error is not None
        assert "OperationalError" in vac_err_report.vacuum_error

        # 4. After quiescing connections, --apply --vacuum truncates WAL and removes marker bytes.
        with _SaSession(bind) as db:
            retired_report = reseal_all_plaintext_phi(db, apply=True, vacuum=True)
        payload = retired_report.to_json()
        assert payload["completion_scope"] == "live_sql_rows"
        assert payload["logical_rows_completed"] is True
        assert retired_report.remaining_plaintext_rows == 0
        sr_done = retired_report.storage_retirement
        assert sr_done is not None
        assert sr_done.wal_checkpoint_truncated is True
        assert sr_done.wal_checkpoint_busy is False
        assert sr_done.vacuum_executed is True
        assert sr_done.vacuum_error is None
        assert sr_done.remaining_wal_frames == 0

        assert marker_bytes not in db_path.read_bytes()
        if wal_path.exists():
            assert marker_bytes not in wal_path.read_bytes()
    finally:
        bind.dispose()


def test_phi_reseal_edges_non_sqlite_delete_journal_missing_tables_and_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cover non-SQLite report, non-WAL vacuum, missing tables, and validation guards."""
    from types import SimpleNamespace

    from sqlalchemy import create_engine as _create_engine
    from sqlalchemy.orm import Session as _SaSession

    from fluctara.db.phi_reseal import (
        ResealRefused,
        reseal_all_plaintext_phi,
        retire_sqlite_plaintext_copies,
    )

    # 1. Non-SQLite backend returns an honest non-SQLite custody report (phi_reseal.py:356).
    pg_report = retire_sqlite_plaintext_copies(
        SimpleNamespace(dialect=SimpleNamespace(name="postgresql")), vacuum=True
    )
    assert pg_report.backend == "postgresql"
    assert pg_report.wal_checkpoint_attempted is False
    assert pg_report.vacuum_executed is False

    # 2. SQLite connection without isolation_level and non-WAL journal.
    class _DeleteModeCursor:
        def execute(self, sql: str) -> _DeleteModeCursor:
            self._sql = sql
            return self

        def fetchone(self) -> tuple[Any, ...]:
            return ("delete",)

        def close(self) -> None:
            return None

    class _NoIsolationConn:
        def cursor(self) -> _DeleteModeCursor:
            return _DeleteModeCursor()

        def close(self) -> None:
            return None

    no_iso_bind = SimpleNamespace(
        dialect=SimpleNamespace(name="sqlite"),
        raw_connection=lambda: _NoIsolationConn(),
    )
    del_report = retire_sqlite_plaintext_copies(no_iso_bind, vacuum=True)
    assert del_report.wal_checkpoint_attempted is False
    assert del_report.wal_checkpoint_truncated is True
    assert del_report.vacuum_executed is True

    # 3. Missing tables skip cleanly and invalid batch_size / engines refuse.
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "test-phi-reseal-edge-key-32-bytes!!")
    empty_engine = _create_engine(sqlite_url_for_path(tmp_path / "empty_tables.db"), future=True)
    try:
        with _SaSession(empty_engine) as db:
            with pytest.raises(ResealRefused, match="batch_size"):
                reseal_all_plaintext_phi(db, batch_size=0)
            with pytest.raises(ResealRefused, match="do not seal at rest"):
                reseal_all_plaintext_phi(db, engines=("not_a_sealed_engine",))
            empty_report = reseal_all_plaintext_phi(db, apply=False)
            assert empty_report.remaining_plaintext_rows == 0
    finally:
        empty_engine.dispose()
