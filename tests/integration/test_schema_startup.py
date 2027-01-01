# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Migration ownership, concurrent startup and resumable indexes
"""Exercise public schema upgrades on disposable SQLite and PostgreSQL databases."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from io import StringIO
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.engine import make_url

from fluctara.db.engine import init_db


def _config(url: str) -> Config:
    """Bind Alembic to this test's database independently of process settings."""
    config = Config("alembic.ini")
    config.attributes["fluctara_explicit_database_url"] = url
    return config


def test_service_does_not_create_tables_a_later_revision_owns(studio_database_url: str) -> None:
    """An old versioned database stays upgradeable after an early service start."""
    config = _config(studio_database_url)
    command.upgrade(config, "c3d4e5f6a7b8")
    engine = create_engine(studio_database_url)
    try:
        before = set(inspect(engine).get_table_names())
        assert "alembic_version" in before
        assert "notification_escalation_policies" not in before
        with pytest.raises(RuntimeError, match="alembic upgrade head"):
            init_db(studio_database_url)
        assert set(inspect(engine).get_table_names()) == before
        command.upgrade(config, "head")
        assert "notification_escalation_policies" in inspect(engine).get_table_names()
    finally:
        engine.dispose()


def test_duplicate_groups_keep_the_latest_row_across_batches(studio_database_url: str) -> None:
    """Retain distinct owners of a key and only the newest version in each group."""
    config = _config(studio_database_url)
    command.upgrade(config, "e5f6a7b8c9d0")
    engine = create_engine(studio_database_url)
    try:
        with engine.begin() as db:
            if db.dialect.name == "postgresql":
                db.exec_driver_sql("CREATE TABLE prune_audit (transaction_id bigint)")
                db.exec_driver_sql(
                    """
                    CREATE FUNCTION log_prune() RETURNS trigger LANGUAGE plpgsql AS $$
                    BEGIN
                        INSERT INTO prune_audit VALUES (txid_current());
                        RETURN OLD;
                    END
                    $$
                    """
                )
                db.exec_driver_sql(
                    "CREATE TRIGGER log_prune AFTER DELETE ON generic_store "
                    "FOR EACH ROW EXECUTE FUNCTION log_prune()"
                )
            db.execute(
                text(
                    "INSERT INTO generic_store (engine, entity_type, entity_id, data_json) "
                    "VALUES (:engine, :kind, :key, :value)"
                ),
                [
                    {"engine": "first", "kind": "item", "key": "same", "value": str(i)}
                    for i in range(2003)
                ]
                + [
                    {"engine": "first", "kind": "item", "key": "other", "value": "3000"},
                    {"engine": "second", "kind": "item", "key": "same", "value": "4000"},
                    {"engine": "first", "kind": "task", "key": "same", "value": "5000"},
                ],
            )
        command.upgrade(config, "f6a7b8c9d0e1")
        with engine.connect() as db:
            assert db.scalars(text("SELECT data_json FROM generic_store ORDER BY id")).all() == [
                "2002",
                "3000",
                "4000",
                "5000",
            ]
            if db.dialect.name == "postgresql":
                batches = db.scalars(
                    text("SELECT count(*) FROM prune_audit GROUP BY transaction_id ORDER BY 1")
                )
                assert batches.all() == [2, 1000, 1000]
        indexes = inspect(engine).get_indexes("generic_store")
        unique = next(index for index in indexes if index["name"] == "uq_gs_entity")
        assert unique["unique"]
        assert unique["column_names"] == ["engine", "entity_type", "entity_id"]
    finally:
        engine.dispose()


def test_postgresql_offline_indexes_run_outside_the_transaction() -> None:
    """Generated SQL must commit before building indexes and resume before stamping."""
    output = StringIO()
    config = Config("alembic.ini", output_buffer=output)
    config.attributes["fluctara_explicit_database_url"] = "postgresql+psycopg:///offline"
    command.upgrade(config, "c3d4e5f6a7b8:d4e5f6a7b8c9", sql=True)
    sql = output.getvalue()
    assert sql.count("CREATE INDEX CONCURRENTLY") == 3
    before, _, after = sql.partition("CREATE INDEX CONCURRENTLY ix_ent_sessions_protocol")
    assert before.rstrip().endswith("COMMIT;")
    assert "BEGIN;" in after
    assert "UPDATE alembic_version" in after
    assert "IF NOT EXISTS" not in sql


def _launch(url: str, name: str) -> None:
    """Use the same public upgrade command as deploy/container-start.sh."""
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=Path(__file__).resolve().parents[2],
        env={**os.environ, "FLUCTARA_DB_URL": url, "PGAPPNAME": name},
        check=True,
        timeout=120,
    )


def _wait_for_start(engine: Engine, name: str, *, first: bool) -> str:
    """Observe the real database session before releasing the blocking table lock."""
    deadline = time.monotonic() + 50
    query = text(
        "SELECT state, wait_event, query FROM pg_stat_activity "
        "WHERE datname = current_database() AND application_name = :name"
    )
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as monitor:
        while time.monotonic() < deadline:
            row = monitor.execute(query, {"name": name}).first()
            if row and (
                row.wait_event == "relation"
                if first
                else row.state == "idle" and row.query == "ROLLBACK"
            ):
                return str(row.query)
            time.sleep(0.025)
    raise AssertionError("migration session did not reach the expected wait")


@pytest.mark.parametrize("studio_database_url", ["postgresql"], indirect=True)
def test_two_starts_share_one_postgresql_upgrade(studio_database_url: str) -> None:
    """Wait behind a real index build and refuse a third start with a short lock timeout."""
    config = _config(studio_database_url)
    command.upgrade(config, "c3d4e5f6a7b8")
    engine = create_engine(studio_database_url)
    name = "boot-" + uuid4().hex
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            with engine.begin() as gate:
                gate.exec_driver_sql("LOCK TABLE ent_sessions IN ACCESS EXCLUSIVE MODE")
                first = pool.submit(_launch, studio_database_url, name)
                building = _wait_for_start(engine, name, first=True)
                assert "CREATE INDEX CONCURRENTLY" in building
                base = make_url(studio_database_url)
                options = f"{base.query.get('options', '')} -clock_timeout=150ms"
                impatient = base.update_query_dict({"options": options})
                with pytest.raises(TimeoutError, match="schema"):
                    command.upgrade(
                        _config(impatient.render_as_string(hide_password=False)), "head"
                    )
                follower = base.update_query_dict({"application_name": name + "-second"})
                second = pool.submit(
                    command.upgrade, _config(follower.render_as_string(hide_password=False)), "head"
                )
                _wait_for_start(engine, name + "-second", first=False)
            first.result(timeout=120)
            second.result(timeout=120)
        command.upgrade(config, "head")
        assert "notification_escalation_policies" in inspect(engine).get_table_names()
    finally:
        engine.dispose()


@pytest.mark.parametrize("studio_database_url", ["postgresql"], indirect=True)
def test_interrupted_index_build_cannot_hide_a_different_definition(
    studio_database_url: str,
) -> None:
    """Accept an already completed index but refuse a name with different columns."""
    config = _config(studio_database_url)
    command.upgrade(config, "c3d4e5f6a7b8")
    engine = create_engine(studio_database_url)
    try:
        with engine.begin() as db:
            db.exec_driver_sql(
                "CREATE INDEX ix_ent_sessions_protocol ON ent_sessions (protocol_id)"
            )
            db.exec_driver_sql("CREATE INDEX ix_biometric_device_type ON biometric_records (id)")
        with pytest.raises(RuntimeError, match="ix_biometric_device_type"):
            command.upgrade(config, "d4e5f6a7b8c9")
        with engine.connect() as db:
            assert db.scalar(text("SELECT version_num FROM alembic_version")) == "c3d4e5f6a7b8"
    finally:
        engine.dispose()
