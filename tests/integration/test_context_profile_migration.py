# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Context profile migration tests
"""Alembic round-trip proof for encrypted short-retention context storage."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from tests.migration_support import REVERSIBLE_HEAD


def test_context_profile_upgrade_downgrade_reupgrade(tmp_path: Path) -> None:
    """The context revision adds and removes only its owned tables."""

    repository = Path(__file__).resolve().parents[2]
    database = tmp_path / "context-migration.db"
    url = f"sqlite:///{database}"
    config = Config(str(repository / "alembic.ini"))
    config.set_main_option("script_location", str(repository / "src/fluctara/db/migrations"))
    config.set_main_option("sqlalchemy.url", url)

    command.upgrade(config, "c4d5e6f7a8b9")
    engine = create_engine(url)
    assert "context_profiles" not in inspect(engine).get_table_names()
    engine.dispose()

    command.upgrade(config, REVERSIBLE_HEAD)
    engine = create_engine(url)
    inspector = inspect(engine)
    assert {"context_profiles", "context_events"} <= set(inspector.get_table_names())
    assert "uq_context_profile_owner" in {
        index["name"] for index in inspector.get_indexes("context_profiles")
    }
    assert {
        "uq_context_event_revision",
        "uq_context_event_replay",
        "ix_context_event_retention",
    } <= {index["name"] for index in inspector.get_indexes("context_events")}
    engine.dispose()

    command.downgrade(config, "c4d5e6f7a8b9")
    engine = create_engine(url)
    tables = set(inspect(engine).get_table_names())
    engine.dispose()
    assert "context_profiles" not in tables
    assert "context_events" not in tables
    assert "body_profiles" in tables

    command.upgrade(config, "head")
    engine = create_engine(url)
    assert {"context_profiles", "context_events"} <= set(inspect(engine).get_table_names())
    engine.dispose()
