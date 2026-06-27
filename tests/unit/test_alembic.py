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
from sqlalchemy import create_engine, inspect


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
