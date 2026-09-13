# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Body and sensory profile migration tests
"""Alembic round-trip proof for encrypted Body and Sensory Profile storage."""

from __future__ import annotations

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

from tests.migration_support import REVERSIBLE_HEAD


def test_body_profile_revision_upgrade_downgrade_reupgrade(tmp_path: Path) -> None:
    """The profile revision adds and cleanly removes only its owned tables."""

    repository = Path(__file__).resolve().parents[2]
    database = tmp_path / "profile-migration.db"
    url = f"sqlite:///{database}"
    config = Config(str(repository / "alembic.ini"))
    config.set_main_option("script_location", str(repository / "src/fluctara/db/migrations"))
    config.set_main_option("sqlalchemy.url", url)

    command.upgrade(config, "b4c5d6e7f8a9")
    engine = create_engine(url)
    assert "body_profiles" not in inspect(engine).get_table_names()
    engine.dispose()

    command.upgrade(config, REVERSIBLE_HEAD)
    engine = create_engine(url)
    inspector = inspect(engine)
    assert {"body_profiles", "body_profile_revisions"} <= set(inspector.get_table_names())
    assert "uq_body_profile_owner" in {
        index["name"] for index in inspector.get_indexes("body_profiles")
    }
    assert {"uq_body_profile_revision", "uq_body_profile_replay"} <= {
        index["name"] for index in inspector.get_indexes("body_profile_revisions")
    }
    engine.dispose()

    command.downgrade(config, "b4c5d6e7f8a9")
    engine = create_engine(url)
    tables = set(inspect(engine).get_table_names())
    engine.dispose()
    assert "body_profiles" not in tables
    assert "body_profile_revisions" not in tables
    assert "operational_observations" in tables

    command.upgrade(config, "head")
    engine = create_engine(url)
    assert {"body_profiles", "body_profile_revisions"} <= set(inspect(engine).get_table_names())
    engine.dispose()
