# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Alembic

from __future__ import annotations

import contextlib
import os
import tempfile

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text


def test_upgrade_creates_tables() -> None:
    """Alembic head creates the expected production tables."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    db_url = f"sqlite:///{db_path}"
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")
    engine = create_engine(db_url)
    inspector = inspect(engine)
    tables = inspector.get_table_names()
    engine.dispose()
    with contextlib.suppress(OSError):
        os.unlink(db_path)
    assert "users" in tables
    assert "ent_sessions" in tables
    assert "biometric_records" in tables
    assert "notification_escalation_policies" in tables
    assert "alembic_version" in tables


def test_downgrade_and_upgrade() -> None:
    """Alembic can return to base and re-apply head on a clean database."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    db_url = f"sqlite:///{db_path}"
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", db_url)
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "base")
    engine = create_engine(db_url)
    inspector = inspect(engine)
    tables_after_down = inspector.get_table_names()
    engine.dispose()
    command.upgrade(cfg, "head")
    engine2 = create_engine(db_url)
    inspector2 = inspect(engine2)
    tables_after_up = inspector2.get_table_names()
    engine2.dispose()
    with contextlib.suppress(OSError):
        os.unlink(db_path)
    assert "users" not in tables_after_down
    assert "users" in tables_after_up


def test_generic_store_dedup_migration_keeps_newest_and_adds_unique_index() -> None:
    """The generic_store migration collapses duplicates (newest wins) + locks uniqueness."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = f.name
    db_url = f"sqlite:///{db_path}"
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", db_url)
    # Stop one revision before the unique index so duplicates can be seeded.
    command.upgrade(cfg, "e5f6a7b8c9d0")
    engine = create_engine(db_url)
    with engine.begin() as conn:
        for marker in ("oldest", "middle", "newest"):
            conn.execute(
                text(
                    "INSERT INTO generic_store (engine, entity_type, entity_id, data_json) "
                    "VALUES ('eng', 'item', 'dup', :d)"
                ),
                {"d": f'{{"v": "{marker}"}}'},
            )
    engine.dispose()

    command.upgrade(cfg, "head")

    engine = create_engine(db_url)
    with engine.begin() as conn:
        rows = conn.execute(
            text("SELECT data_json FROM generic_store WHERE entity_id = 'dup'")
        ).fetchall()
        indexes = {r[1] for r in conn.execute(text("PRAGMA index_list('generic_store')"))}
    engine.dispose()
    with contextlib.suppress(OSError):
        os.unlink(db_path)

    assert len(rows) == 1
    assert "newest" in rows[0][0]
    assert "uq_gs_entity" in indexes
