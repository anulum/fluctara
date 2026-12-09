# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Alembic Environment Tests
"""Real online and offline commands through the production Alembic environment."""

from __future__ import annotations

import sqlite3
from io import StringIO
from pathlib import Path
from typing import cast

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine, create_engine, event, inspect

from fluctara.db.engine import sqlite_url_for_path


def test_alembic_online_environment_upgrades_sqlite_head(tmp_path: Path) -> None:
    database = tmp_path / "online.db"
    database_url = sqlite_url_for_path(database)
    config = Config("alembic.ini")
    config.attributes["fluctara_explicit_database_url"] = database_url

    command.upgrade(config, "head")

    engine = create_engine(database_url)
    try:
        tables = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()
    assert {"alembic_version", "users", "session_history_records"} <= tables


def test_alembic_sqlite_connection_enforces_foreign_keys(tmp_path: Path) -> None:
    """Migration connections reject an orphan before any revision can write one."""
    database = tmp_path / "foreign-keys.db"
    config = Config("alembic.ini")
    config.attributes["fluctara_explicit_database_url"] = sqlite_url_for_path(database)
    observed: list[int] = []

    def inspect_migration_connection(connection: Connection) -> None:
        """Exercise SQLite's FK constraint on the actual online Alembic connection."""
        if connection.engine.url.database != str(database):
            return
        dbapi = cast(sqlite3.Connection, connection.connection.driver_connection)
        observed.append(int(dbapi.execute("PRAGMA foreign_keys").fetchone()[0]))
        dbapi.execute("CREATE TEMP TABLE fk_parent (id INTEGER PRIMARY KEY)")
        dbapi.execute("CREATE TEMP TABLE fk_child (parent_id INTEGER REFERENCES fk_parent(id))")
        with pytest.raises(sqlite3.IntegrityError):
            dbapi.execute("INSERT INTO fk_child (parent_id) VALUES (999)")
        dbapi.execute("INSERT INTO fk_parent (id) VALUES (1)")
        dbapi.execute("INSERT INTO fk_child (parent_id) VALUES (1)")

    event.listen(Engine, "engine_connect", inspect_migration_connection)
    try:
        command.upgrade(config, "head")
    finally:
        event.remove(Engine, "engine_connect", inspect_migration_connection)
    assert observed == [1]


def test_alembic_offline_environment_emits_initial_schema() -> None:
    output = StringIO()
    config = Config("alembic.ini", output_buffer=output)
    config.attributes["fluctara_explicit_database_url"] = "sqlite:///:memory:"

    command.upgrade(config, "882bcf62f48f", sql=True)

    sql = output.getvalue()
    assert "CREATE TABLE users" in sql
    assert "CREATE TABLE alembic_version" in sql
    assert "INSERT INTO alembic_version" in sql
