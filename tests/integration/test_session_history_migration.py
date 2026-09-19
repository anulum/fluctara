# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session history migration tests
"""Alembic round-trip proof for private history and offline recovery tables."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from tests.migration_support import REVERSIBLE_HEAD


def test_session_history_upgrade_downgrade_reupgrade(tmp_path: Path) -> None:
    """The history revision adds and removes only its three owned tables."""

    repository = Path(__file__).resolve().parents[2]
    database = tmp_path / "history-migration.db"
    url = f"sqlite:///{database}"
    config = Config(str(repository / "alembic.ini"))
    config.set_main_option("script_location", str(repository / "src/fluctara/db/migrations"))
    config.set_main_option("sqlalchemy.url", url)

    command.upgrade(config, "f3b4c5d6e7f8")
    engine = create_engine(url)
    assert "session_history_records" not in inspect(engine).get_table_names()
    engine.dispose()

    command.upgrade(config, REVERSIBLE_HEAD)
    engine = create_engine(url)
    inspector = inspect(engine)
    assert {
        "session_history_records",
        "session_history_annotations",
        "session_history_sync_operations",
    } <= set(inspector.get_table_names())
    assert {
        "uq_session_history_owner_id",
        "uq_session_history_owner_replay",
        "ix_session_history_owner_created",
    } <= {index["name"] for index in inspector.get_indexes("session_history_records")}
    engine.dispose()

    command.downgrade(config, "f3b4c5d6e7f8")
    engine = create_engine(url)
    tables = set(inspect(engine).get_table_names())
    engine.dispose()
    assert "session_history_records" not in tables
    assert "session_history_annotations" not in tables
    assert "session_history_sync_operations" not in tables
    assert "constraint_candidates" in tables

    command.upgrade(config, "head")
    engine = create_engine(url)
    assert "session_history_records" in inspect(engine).get_table_names()
    engine.dispose()
