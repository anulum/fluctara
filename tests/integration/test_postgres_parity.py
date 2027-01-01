# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test PostgreSQL Parity
"""Live-PostgreSQL parity suite for the ORM layer (4.3).

Hermetic: the whole module skips unless ``FLUCTARA_TEST_PG_URL`` points at a
disposable PostgreSQL database (the CI ``postgres`` job provides a service
container; developers can export their own). With it, the suite proves the
Alembic migration chain applies cleanly on PostgreSQL and that the
GenericStore upsert semantics match SQLite exactly.
"""

from __future__ import annotations

import json
import os
import secrets
import time
import uuid
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from queue import Queue

import pytest
from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from fluctara.clinical.orm_scip_compat_store import ORMScipCompatStore
from fluctara.contracts.frames import FrameEnvelope, parse_frame
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import EvidenceMigrationRecord, GenericStore
from fluctara.db.persistent import PersistentEngineMixin
from fluctara.evidence.store import EvidenceFrameStore
from fluctara.health_data.store import ConsentMissing, HealthDataStore
from fluctara.ops.evidence_store_migration import (
    EvidenceMigrationError,
    configure_timescale,
    migrate_evidence_store,
    rollback_evidence_migration,
    upgrade_database,
)
from fluctara.ops.recovery_restore import RecoveryDrillError, run_recovery_drill
from fluctara.privacy.rights import RightsJobStore
from tests.integration.recovery_drill_support import (
    create_bundle,
    make_postgres_plan,
    recovery_environment,
    seed_postgres_rights,
)

PG_URL = os.environ.get("FLUCTARA_TEST_PG_URL", "")
RECOVERY_PG_URL = os.environ.get("FLUCTARA_TEST_RECOVERY_PG_URL", PG_URL)

pytestmark = pytest.mark.skipif(
    not PG_URL,
    reason="FLUCTARA_TEST_PG_URL not set (live-PostgreSQL parity runs in the CI postgres job)",
)

if PG_URL:  # driver only needed when the lane is active
    pytest.importorskip("psycopg", reason="postgres extra (psycopg) not installed")


@pytest.fixture(scope="module")
def pg_engine() -> Iterator[Engine]:
    from alembic import command
    from alembic.config import Config

    repo_root = Path(__file__).resolve().parents[2]
    config = Config(str(repo_root / "alembic.ini"))
    config.set_main_option("script_location", str(repo_root / "src/fluctara/db/migrations"))
    config.attributes["fluctara_explicit_database_url"] = PG_URL
    command.upgrade(config, "head")
    engine = create_engine(PG_URL, pool_pre_ping=True)
    assert configure_timescale(engine, required=True) is True
    yield engine
    engine.dispose()


@pytest.fixture()
def pg_session(pg_engine: Engine) -> Iterator[Session]:
    with Session(pg_engine) as session:
        yield session


@pytest.fixture()
def plain_pg_engine() -> Iterator[Engine]:
    """Provide a fresh, plain PostgreSQL database to the requesting test."""
    with _empty_database() as engine:
        yield engine


@contextmanager
def _empty_database(server: str = PG_URL) -> Iterator[Engine]:
    """Create a disposable PostgreSQL database without the Timescale extension."""

    database_name = f"fluctara_plain_{uuid.uuid4().hex}"
    admin_url = make_url(server).set(database="postgres")
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    with admin.connect() as connection:
        connection.exec_driver_sql(f'CREATE DATABASE "{database_name}" TEMPLATE template0')
    engine = create_engine(make_url(server).set(database=database_name), poolclass=NullPool)
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.connect() as connection:
            connection.execute(
                text(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                    "WHERE datname = :database AND pid <> pg_backend_pid()"
                ),
                {"database": database_name},
            )
            connection.exec_driver_sql(f'DROP DATABASE "{database_name}"')
        admin.dispose()


def _make_store(session: Session) -> PersistentEngineMixin:
    from fluctara.db.persistent import PersistentEngineMixin

    class _Store(PersistentEngineMixin):
        _engine_name = "pg_parity"

        def __init__(self, db: Session) -> None:
            self._init_persistent(db)

    return _Store(session)


class TestMigrationsOnPostgres:
    def test_questionnaire_session_fk_migration_is_reversible(
        self,
        plain_pg_engine: Engine,
    ) -> None:
        """The soft session reference survives a real PostgreSQL round trip."""

        from alembic import command
        from alembic.config import Config

        repo_root = Path(__file__).resolve().parents[2]
        config = Config(str(repo_root / "alembic.ini"))
        config.set_main_option("script_location", str(repo_root / "src/fluctara/db/migrations"))
        config.attributes["fluctara_explicit_database_url"] = plain_pg_engine.url.render_as_string(
            hide_password=False
        )

        command.upgrade(config, "f6a7b8c9d0e1")
        before = {
            tuple(foreign_key["constrained_columns"]): foreign_key
            for foreign_key in inspect(plain_pg_engine).get_foreign_keys("questionnaire_responses")
        }
        assert before[("session_id",)]["referred_table"] == "ent_sessions"
        assert before[("user_id",)]["referred_table"] == "users"

        command.upgrade(config, "a7b8c9d0e1f2")
        upgraded = {
            tuple(foreign_key["constrained_columns"]): foreign_key
            for foreign_key in inspect(plain_pg_engine).get_foreign_keys("questionnaire_responses")
        }
        assert ("session_id",) not in upgraded
        assert upgraded[("user_id",)]["referred_table"] == "users"

        command.downgrade(config, "f6a7b8c9d0e1")
        restored = {
            tuple(foreign_key["constrained_columns"]): foreign_key
            for foreign_key in inspect(plain_pg_engine).get_foreign_keys("questionnaire_responses")
        }
        session_foreign_key = restored[("session_id",)]
        assert session_foreign_key["name"] == ("fk_questionnaire_responses_session_id_ent_sessions")
        assert session_foreign_key["referred_table"] == "ent_sessions"
        assert session_foreign_key["referred_columns"] == ["id"]
        assert session_foreign_key["options"] == {"ondelete": "SET NULL"}

        command.upgrade(config, "a7b8c9d0e1f2")

    def test_upgrade_head_creates_schema(self, pg_engine: Engine) -> None:
        tables = set(inspect(pg_engine).get_table_names())
        assert "generic_store" in tables
        assert "alembic_version" in tables
        # The migration chain landed in full, not just the head stamp.
        assert len(tables) >= 16, sorted(tables)

    def test_generic_store_upsert_target_constraint_exists(self, pg_engine: Engine) -> None:
        # ON CONFLICT (engine, entity_type, entity_id) needs the unique
        # constraint from migration f6a7b8c9d0e1 to exist on PostgreSQL.
        inspector = inspect(pg_engine)
        unique_sets = [
            tuple(constraint["column_names"])
            for constraint in inspector.get_unique_constraints("generic_store")
        ] + [
            tuple(index["column_names"])
            for index in inspector.get_indexes("generic_store")
            if index.get("unique")
        ]
        assert ("engine", "entity_type", "entity_id") in unique_sets, unique_sets

    def test_evidence_frames_is_timescale_hypertable(self, pg_engine: Engine) -> None:
        """The disposable PostgreSQL target uses the real Timescale extension."""

        with pg_engine.connect() as connection:
            extension = connection.scalar(
                text("SELECT extversion FROM pg_extension WHERE extname='timescaledb'")
            )
            hypertable = connection.scalar(
                text(
                    "SELECT COUNT(*) FROM timescaledb_information.hypertables "
                    "WHERE hypertable_name='evidence_frames'"
                )
            )
        assert extension
        assert hypertable == 1

    def test_timescale_requirement_fails_on_plain_postgresql(
        self,
        plain_pg_engine: Engine,
    ) -> None:
        """A real PostgreSQL database without the extension remains plain or fails closed."""

        assert configure_timescale(plain_pg_engine) is False
        with pytest.raises(EvidenceMigrationError, match="extension is not installed"):
            configure_timescale(plain_pg_engine, required=True)

    def test_upgrade_preserves_populated_rows_and_open_studies(
        self, plain_pg_engine: Engine
    ) -> None:
        """Upgrade a populated pre-alignment database without rewriting complete records."""
        from alembic import command

        from tests.alembic_support import alembic_config

        engine = plain_pg_engine
        config = alembic_config(engine.url.render_as_string(hide_password=False))
        command.upgrade(config, "c3d4e5f6a7b9")
        queries = (
            "SELECT xmin::text, data_json, created_at, updated_at FROM generic_store",
            "SELECT xmin::text, stages_json, created_at FROM notification_escalation_policies",
            "SELECT xmin::text, responses_json, submitted_at FROM questionnaire_responses",
        )
        with engine.begin() as db:
            db.exec_driver_sql(
                "INSERT INTO users (id,email,display_name,password_hash,created_at,is_active) "
                "VALUES ('probe','test@example.invalid','Probe','unused',CURRENT_TIMESTAMP,true)"
            )
            db.exec_driver_sql(
                "INSERT INTO generic_store (engine,entity_type,entity_id,data_json,version) "
                """VALUES ('probe','item','kept','{"sample":1}',7)"""
            )
            db.exec_driver_sql(
                "INSERT INTO notification_escalation_policies "
                "(id,user_id,name,stages_json,created_at) "
                "VALUES ('kept','probe','Default','[1]',CURRENT_TIMESTAMP)"
            )
            db.exec_driver_sql(
                "INSERT INTO questionnaire_responses "
                "(id,template_id,user_id,timing,responses_json,submitted_at) "
                "VALUES ('kept','tpl','probe','pre','[2]',CURRENT_TIMESTAMP)"
            )
            before = [db.exec_driver_sql(query).one() for query in queries]
            db.exec_driver_sql(
                "INSERT INTO generic_store "
                "(engine,entity_type,entity_id,data_json,version,updated_at) "
                "VALUES ('probe','item','partial','[3]',8,NULL)"
            )
            db.exec_driver_sql(
                "INSERT INTO self_tracking_studies "
                "(owner_id,study_id,protocol_sha256,protocol_json,status,created_at,updated_at) "
                "VALUES ('probe','study','digest','opaque','active',"
                "CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)"
            )
            db.exec_driver_sql(
                "INSERT INTO self_tracking_periods "
                "(owner_id,study_id,period_index,phase,plan_json,observation_json) "
                "VALUES ('probe','study',0,'baseline','plan','observation')"
            )

        command.upgrade(config, "head")
        command.check(config)
        with engine.connect() as db:
            assert db.exec_driver_sql(
                "SELECT data_json,version,updated_at IS NOT NULL FROM generic_store "
                "WHERE entity_id='partial'"
            ).one() == ("[3]", 8, True)
            assert db.exec_driver_sql(
                "SELECT protocol_json,allocation_json,plan_json,observation_json,playback_json "
                "FROM self_tracking_studies JOIN self_tracking_periods USING (owner_id,study_id)"
            ).one() == ("opaque", None, "plan", "observation", None)
            # PostgreSQL assigns a new xmin even for an UPDATE that leaves values identical.
            for query, original in zip(queries, before, strict=True):
                assert original in db.exec_driver_sql(query).all()

    def test_alembic_check_and_notification_schema_round_trip(
        self,
        plain_pg_engine: Engine,
    ) -> None:
        """PostgreSQL head schema matches ORM metadata and reverses f9a0b1c2d3e4 cleanly."""

        from alembic import command
        from alembic.config import Config

        repo_root = Path(__file__).resolve().parents[2]
        config = Config(str(repo_root / "alembic.ini"))
        config.set_main_option("script_location", str(repo_root / "src/fluctara/db/migrations"))
        config.attributes["fluctara_explicit_database_url"] = plain_pg_engine.url.render_as_string(
            hide_password=False
        )

        command.upgrade(config, "head")
        command.check(config)
        command.downgrade(config, "c3d4e5f6a7b9")
        command.upgrade(config, "head")
        command.check(config)


class TestGenericStoreParityOnPostgres:
    def test_upsert_insert_then_update(self, pg_session: Session) -> None:
        store = _make_store(pg_session)
        eid = uuid.uuid4().hex
        store._store("item", eid, {"v": 1}, user_id="alice")
        store._store("item", eid, {"v": 2, "extra": True})
        assert store._load("item", eid) == {"v": 2, "extra": True}

    def test_omitted_owner_is_preserved_on_update(self, pg_session: Session) -> None:
        # The COALESCE(excluded.user_id, user_id) semantics must match SQLite:
        # an update without user_id keeps the stored owner.
        store = _make_store(pg_session)
        eid = uuid.uuid4().hex
        store._store("owned", eid, {"v": 1}, user_id="alice")
        store._store("owned", eid, {"v": 2})
        assert store._load_owned("owned", eid, "alice") == {"v": 2}

    def test_owner_scoping_and_counts(self, pg_session: Session) -> None:
        store = _make_store(pg_session)
        prefix = uuid.uuid4().hex[:8]
        entity_type = f"scoped-{prefix}"
        store._store(entity_type, f"{prefix}-a", {"n": 1}, user_id="alice")
        store._store(entity_type, f"{prefix}-b", {"n": 2}, user_id="bob")
        alice_rows = store._list_entities(entity_type, user_id="alice", limit=None)
        assert {row["n"] for row in alice_rows} == {1}
        assert store._count_entities(entity_type, user_id="bob") == 1

    def test_delete_round_trip(self, pg_session: Session) -> None:
        store = _make_store(pg_session)
        eid = uuid.uuid4().hex
        store._store("gone", eid, {"v": 1}, user_id="alice")
        assert store._delete("gone", eid) is True
        assert store._load("gone", eid) is None
        assert store._delete("gone", eid) is False

    def test_concurrent_upserts_collapse_to_one_row(self, pg_engine: Engine) -> None:
        # Two sessions racing the same key must both succeed and end with one
        # row — the exact duplicate-row race the upsert was built to close.
        eid = uuid.uuid4().hex
        entity_type = f"race-{uuid.uuid4().hex[:8]}"
        with Session(pg_engine) as s1, Session(pg_engine) as s2:
            _make_store(s1)._store(entity_type, eid, {"writer": 1}, user_id="alice")
            _make_store(s2)._store(entity_type, eid, {"writer": 2})
        with Session(pg_engine) as check:
            store = _make_store(check)
            assert store._count_entities(entity_type) == 1
            assert store._load(entity_type, eid) == {"writer": 2}


class TestEvidenceFrameStoreOnTimescale:
    """Frame custody, isolation, retention and reconnect on the live extension."""

    @staticmethod
    def _frame() -> FrameEnvelope:
        fixture = Path(__file__).parents[1] / "fixtures/frame_contract_v1_examples.json"
        return parse_frame(json.loads(fixture.read_text(encoding="utf-8"))[0])

    def test_owner_isolation_export_and_retention(self, pg_session: Session) -> None:
        frame = self._frame()
        now = datetime.now(UTC)
        owner = f"pg-owner-{uuid.uuid4().hex}"
        other = f"pg-other-{uuid.uuid4().hex}"
        store = EvidenceFrameStore(pg_session)
        stored = store.ingest(owner, frame, tenant_id="tenant", received_at=now)
        store.ingest(other, frame, tenant_id="tenant", received_at=now)

        assert store.get(owner, frame.frame_id, tenant_id="tenant") == stored
        assert store.get(owner, frame.frame_id, tenant_id="other") is None
        assert len(store.export(owner, tenant_id="tenant").frames) == 1
        assert (
            store.purge_before(
                owner,
                now + timedelta(seconds=1),
                tenant_id="tenant",
            )
            == 1
        )
        assert store.count(owner, tenant_id="tenant") == 0
        assert store.count(other, tenant_id="tenant") == 1

    def test_pool_pre_ping_recovers_terminated_backend(self, pg_engine: Engine) -> None:
        """A dead pooled connection is discarded before the next evidence query."""

        with pg_engine.connect() as connection:
            backend_pid = int(connection.scalar(text("SELECT pg_backend_pid()")))
        terminator = create_engine(PG_URL, poolclass=NullPool)
        try:
            with terminator.begin() as connection:
                assert connection.scalar(
                    text("SELECT pg_terminate_backend(:pid)"), {"pid": backend_pid}
                )
        finally:
            terminator.dispose()
        with pg_engine.connect() as recovered:
            assert recovered.scalar(text("SELECT 1")) == 1

    def test_source_write_during_live_cutover_fails_and_cleans_target(
        self,
        pg_engine: Engine,
        tmp_path: Path,
    ) -> None:
        """A source commit made while the real target copies invalidates the cutover."""

        source = tmp_path / "concurrent-source.db"
        source_url = sqlite_url_for_path(source)
        upgrade_database(source_url)
        owner = f"concurrent-source-{uuid.uuid4().hex}"
        frame = self._frame().model_copy(update={"frame_id": f"frame-{uuid.uuid4().hex}"})
        source_engine = create_engine(source_url)
        try:
            with Session(source_engine) as session:
                EvidenceFrameStore(session).ingest(
                    owner,
                    frame,
                    tenant_id="tenant",
                    received_at=datetime(2026, 8, 9, 10, 0, tzinfo=UTC),
                )
        finally:
            source_engine.dispose()

        migration_id = f"concurrent-{uuid.uuid4().hex}"
        with pg_engine.begin() as connection:
            connection.execute(
                text(
                    "CREATE OR REPLACE FUNCTION fluctara_test_delay_evidence_insert() "
                    "RETURNS trigger LANGUAGE plpgsql AS $$ "
                    "BEGIN PERFORM pg_sleep(2); RETURN NEW; END $$"
                )
            )
            connection.execute(
                text(
                    "CREATE TRIGGER fluctara_test_delay_evidence_insert "
                    "BEFORE INSERT ON evidence_frames FOR EACH ROW "
                    "EXECUTE FUNCTION fluctara_test_delay_evidence_insert()"
                )
            )
        try:
            with ThreadPoolExecutor(max_workers=1) as executor:
                future = executor.submit(
                    migrate_evidence_store,
                    source_url,
                    PG_URL,
                    migration_id,
                    backup_root=tmp_path / "backup",
                    require_timescale=True,
                )
                deadline = time.monotonic() + 120
                while time.monotonic() < deadline:
                    with Session(pg_engine) as check:
                        receipt = check.get(EvidenceMigrationRecord, migration_id)
                    if receipt is not None:
                        break
                    time.sleep(0.02)
                else:
                    pytest.fail("migration receipt was not visible while target copy was active")

                source_engine = create_engine(source_url)
                try:
                    with Session(source_engine) as writer:
                        late = frame.model_copy(update={"frame_id": f"late-{uuid.uuid4().hex}"})
                        EvidenceFrameStore(writer).ingest(
                            owner,
                            late,
                            tenant_id="tenant",
                            received_at=datetime(2026, 8, 9, 10, 1, tzinfo=UTC),
                        )
                finally:
                    source_engine.dispose()
                with pytest.raises(EvidenceMigrationError, match="source changed"):
                    future.result(timeout=120)
        finally:
            with pg_engine.begin() as connection:
                connection.execute(
                    text(
                        "DROP TRIGGER IF EXISTS fluctara_test_delay_evidence_insert "
                        "ON evidence_frames"
                    )
                )
                connection.execute(
                    text("DROP FUNCTION IF EXISTS fluctara_test_delay_evidence_insert()")
                )
        with Session(pg_engine) as check:
            assert EvidenceFrameStore(check).count(owner, tenant_id="tenant") == 0

    def test_postgresql_source_migrates_without_sqlite_backup(
        self,
        pg_engine: Engine,
        tmp_path: Path,
    ) -> None:
        """A live PostgreSQL source copies to SQLite without inventing a source backup."""

        owner = f"postgres-source-{uuid.uuid4().hex}"
        frame = self._frame().model_copy(update={"frame_id": f"frame-{uuid.uuid4().hex}"})
        with Session(pg_engine) as session:
            EvidenceFrameStore(session).ingest(
                owner,
                frame,
                tenant_id="tenant",
                received_at=datetime(2026, 8, 9, 11, 0, tzinfo=UTC),
            )
        target_url = sqlite_url_for_path(tmp_path / "postgres-source-target.db")
        migration_id = f"postgres-source-{uuid.uuid4().hex}"
        receipt = migrate_evidence_store(PG_URL, target_url, migration_id)
        assert receipt.backup_manifest is None
        assert receipt.source_rows >= 1
        assert receipt.imported_rows == receipt.source_rows
        assert receipt.source_sha256 == receipt.target_sha256
        rollback = rollback_evidence_migration(target_url, migration_id)
        assert rollback.removed_rows == receipt.imported_rows


class TestScipReadingsReservationOnPostgres:
    """The SCIP reservation is a per-account transaction advisory lock on PostgreSQL."""

    def test_the_reservation_holds_the_account_until_commit(self, pg_engine: Engine) -> None:
        """Another transaction cannot take the account's lock until the holder commits."""
        account = f"scip-{uuid.uuid4().hex[:12]}"
        probe = text("SELECT pg_try_advisory_xact_lock(5523541, hashtext(:subject))")
        with Session(pg_engine) as first, Session(pg_engine) as second:
            ORMScipCompatStore(first).reserve(account)
            assert second.execute(probe, {"subject": account}).scalar_one() is False
            assert second.execute(probe, {"subject": f"other-{account}"}).scalar_one() is True
            second.rollback()
            first.commit()
            assert second.execute(probe, {"subject": account}).scalar_one() is True
            second.rollback()


def test_import_holds_bound_consent_until_commit(plain_pg_engine: Engine) -> None:
    """Observe withdrawal waiting in PostgreSQL and refuse even a replay after it commits."""
    GenericStore.metadata.tables[GenericStore.__tablename__].create(plain_pg_engine)
    owner = "tracker-owner"
    observed_at = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    writer: Queue[int] = Queue()
    with Session(plain_pg_engine) as importing, ThreadPoolExecutor(max_workers=1) as pool:
        store = HealthDataStore(importing)
        store.grant_consent(owner, source="oura", scope=["hrv_rmssd"])
        bound = store.grant_consent(owner, source="oura", scope=["hrv_rmssd"])["id"]

        def withdraw() -> bool:
            """Withdraw the bound grant on an independent connection."""
            # Keep the PID stable across the clean read rollback on this NullPool.
            with plain_pg_engine.connect() as connection, Session(connection) as other:
                other.execute(text("SET lock_timeout = '15s'"))
                other.commit()
                writer.put(other.execute(text("SELECT pg_backend_pid()")).scalar_one())
                result = HealthDataStore(other).withdraw_consent(owner, bound)
                return result is not None and result["revoked_at"] is not None

        def observe_wait(session: Session) -> None:
            """Check the specific blocking pair while the first transaction is open."""
            withdrawal = pool.submit(withdraw)
            pid = writer.get(timeout=120)
            deadline = time.monotonic() + 120
            probe = text("SELECT pg_backend_pid() = ANY(pg_blocking_pids(:pid))")
            while time.monotonic() < deadline:
                if session.scalar(probe, {"pid": pid}):
                    waiting.append(withdrawal)
                    return
                assert not withdrawal.done(), "withdrawal finished before the import committed"
                time.sleep(0.02)
            pytest.fail("the importing session never blocked the withdrawal")

        def submit(key: str) -> str:
            """Identify the grant used by a real connector import."""
            record = store.import_observation(
                owner,
                type_id="hrv_rmssd",
                source="oura",
                source_record_id=key,
                consent_id=bound,
                value=45.0,
                started_at=observed_at,
            )
            return str(record["consent_id"])

        waiting: list[Future[bool]] = []
        event.listen(importing, "before_commit", observe_wait)
        try:
            assert submit("first") == bound
        finally:
            event.remove(importing, "before_commit", observe_wait)
        assert waiting[0].result(timeout=120)
        for key in ("first", "late"):
            with pytest.raises(ConsentMissing):
                submit(key)
            assert not importing.in_transaction()
        assert store.count_observations(owner) == 1


class TestPortableRecoveryOnPostgres:
    """Prove the PostgreSQL archive and the independent rights check on disposable databases."""

    @pytest.fixture()
    def archive_source(self) -> Iterator[Engine]:
        """Use the same private server as the archive clients for this drill."""
        with recovery_environment(), _empty_database(RECOVERY_PG_URL) as source:
            yield source

    def test_rights_archive_checks_the_real_restored_rows(
        self, archive_source: Engine, tmp_path: Path
    ) -> None:
        """Restore an actual dump, protect the occupied target and block a subsequent erasure."""
        source = archive_source
        journal = tmp_path / "independent.db"
        total = seed_postgres_rights(source, journal)
        plan = make_postgres_plan(tmp_path)
        origin = source.url.update_query_dict({"application_name": "fluctara-backup"}).set(
            drivername="postgresql"
        )
        os.environ["FLUCTARA_SOURCE_PG_URL"] = origin.render_as_string(hide_password=False)
        _, manifest = create_bundle(plan, tmp_path)

        with _empty_database(RECOVERY_PG_URL) as target:
            os.environ["FLUCTARA_RESTORE_PG_URL"] = target.url.render_as_string(hide_password=False)
            # A shell default must not redirect the check and leave the client elsewhere.
            defaults = {"PGPORT": "55471", "PGHOSTADDR": "invalid", "PGSERVICE": "unselected"}
            for name, value in defaults.items():
                os.environ[name] = value
                try:
                    with pytest.raises(RecoveryDrillError, match="libpq connection defaults"):
                        run_recovery_drill(plan, manifest, tmp_path / name, rights_journal=journal)
                    assert os.environ[name] == value
                finally:
                    del os.environ[name]
                assert not inspect(target).has_table("rights_tombstones")
            report = run_recovery_drill(plan, manifest, tmp_path / "first", rights_journal=journal)
            assert report.passed
            with target.connect() as restored:
                assert restored.scalar(text("SELECT count(*) FROM rights_tombstones")) == total

        with _empty_database(RECOVERY_PG_URL) as target:
            with target.begin() as occupied:
                occupied.exec_driver_sql("CREATE TABLE existing AS SELECT 42 AS marker")
            os.environ["FLUCTARA_RESTORE_PG_URL"] = target.url.render_as_string(hide_password=False)
            with pytest.raises(RecoveryDrillError, match="target is not empty"):
                run_recovery_drill(plan, manifest, tmp_path / "occupied", rights_journal=journal)
            with target.connect() as protected:
                assert protected.scalar(text("SELECT marker FROM existing")) == 42
                assert not inspect(protected).has_table("rights_tombstones")

        with closing(RightsJobStore(str(journal), hmac_key=secrets.token_bytes(32))) as rights:
            rights.add_tombstone("later-user", "CMP-BACKUP", "later-erasure")
            assert rights.reconcile_tombstones("later-user", authority_code="operator.second") == 1
        with _empty_database(RECOVERY_PG_URL) as target:
            os.environ["FLUCTARA_RESTORE_PG_URL"] = target.url.render_as_string(hide_password=False)
            stale = run_recovery_drill(plan, manifest, tmp_path / "stale", rights_journal=journal)
            assert not stale.passed
            (deletion,) = [check for check in stale.checks if check.state == "failed"]
            assert deletion.name == "deletion_tombstone_reconciliation"
            assert deletion.count == 1
            assert target.url.database and target.url.database not in stale.model_dump_json()
            assert "later-user" not in stale.model_dump_json()
