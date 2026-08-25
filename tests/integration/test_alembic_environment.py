# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Alembic Environment Tests
"""Real online and offline commands through the production Alembic environment."""

from __future__ import annotations

from io import StringIO
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect


def test_alembic_online_environment_upgrades_sqlite_head(tmp_path: Path) -> None:
    database = tmp_path / "online.db"
    database_url = f"sqlite:///{database}"
    config = Config("alembic.ini")
    config.attributes["fluctara_explicit_database_url"] = database_url

    command.upgrade(config, "head")

    engine = create_engine(database_url)
    try:
        tables = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()
    assert {"alembic_version", "users", "session_history_records"} <= tables


def test_alembic_offline_environment_emits_initial_schema() -> None:
    output = StringIO()
    config = Config("alembic.ini", output_buffer=output)
    config.attributes["fluctara_explicit_database_url"] = "sqlite:///:memory:"

    command.upgrade(config, "882bcf62f48f", sql=True)

    sql = output.getvalue()
    assert "CREATE TABLE users" in sql
    assert "CREATE TABLE alembic_version" in sql
    assert "INSERT INTO alembic_version" in sql
