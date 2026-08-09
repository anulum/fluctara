# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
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
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from fluctara.contracts.frames import FrameEnvelope, parse_frame
from fluctara.db.persistent import PersistentEngineMixin
from fluctara.evidence.store import EvidenceFrameStore
from fluctara.ops.evidence_store_migration import configure_timescale

PG_URL = os.environ.get("FLUCTARA_TEST_PG_URL", "")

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
    os.environ["FLUCTARA_DB_URL"] = PG_URL
    command.upgrade(config, "head")
    engine = create_engine(PG_URL, pool_pre_ping=True)
    assert configure_timescale(engine, required=True) is True
    yield engine
    engine.dispose()


@pytest.fixture()
def pg_session(pg_engine: Engine) -> Iterator[Session]:
    with Session(pg_engine) as session:
        yield session


def _make_store(session: Session) -> PersistentEngineMixin:
    from fluctara.db.persistent import PersistentEngineMixin

    class _Store(PersistentEngineMixin):
        _engine_name = "pg_parity"

        def __init__(self, db: Session) -> None:
            self._init_persistent(db)

    return _Store(session)


class TestMigrationsOnPostgres:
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
        store._store("scoped", f"{prefix}-a", {"n": 1}, user_id="alice")
        store._store("scoped", f"{prefix}-b", {"n": 2}, user_id="bob")
        alice_rows = store._list_entities("scoped", user_id="alice", limit=None)
        assert {row["n"] for row in alice_rows} == {1}
        assert store._count_entities("scoped", user_id="bob") == 1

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
        with Session(pg_engine) as s1, Session(pg_engine) as s2:
            _make_store(s1)._store("race", eid, {"writer": 1}, user_id="alice")
            _make_store(s2)._store("race", eid, {"writer": 2})
        with Session(pg_engine) as check:
            store = _make_store(check)
            assert store._count_entities("race") == 1
            assert store._load("race", eid) == {"writer": 2}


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
