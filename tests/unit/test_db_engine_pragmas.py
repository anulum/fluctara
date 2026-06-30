# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test DB Engine SQLite Pragmas
"""Tests that the SQLite engine applies the concurrency-safety pragmas.

The persistent stores serialise same-entity writes in process, but writes to
different entities still hit the file from separate connections; ``busy_timeout``
turns the resulting lock contention into a short wait instead of a SQLITE_BUSY
error, and WAL lets reads proceed alongside the writer. These tests assert both
pragmas are set for a file database and that WAL is correctly skipped (a no-op)
for an in-memory one, while restoring the module globals so other tests keep the
default engine.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from fluctara.db import engine as engine_mod


@pytest.fixture
def restore_engine() -> Iterator[None]:
    """Save and restore the module-level engine/session factory around a test."""
    saved_engine = engine_mod._engine
    saved_factory = engine_mod._SessionLocal
    try:
        yield
    finally:
        engine_mod._engine = saved_engine
        engine_mod._SessionLocal = saved_factory


def _pragma(session: Session, name: str) -> object:
    return session.execute(text(f"PRAGMA {name}")).scalar()


def test_file_engine_enables_wal_fk_and_busy_timeout(tmp_path: Path, restore_engine: None) -> None:
    engine_mod.init_db(f"sqlite:///{tmp_path / 'fluctara.db'}")
    session = engine_mod.get_session()
    try:
        assert _pragma(session, "foreign_keys") == 1
        assert _pragma(session, "busy_timeout") == 5000
        assert str(_pragma(session, "journal_mode")).lower() == "wal"
    finally:
        session.close()


def test_memory_engine_sets_busy_timeout_and_skips_wal(restore_engine: None) -> None:
    engine_mod.init_db("sqlite:///:memory:")
    session = engine_mod.get_session()
    try:
        assert _pragma(session, "foreign_keys") == 1
        assert _pragma(session, "busy_timeout") == 5000
        # WAL is meaningless in memory; the journal stays the in-memory mode.
        assert str(_pragma(session, "journal_mode")).lower() == "memory"
    finally:
        session.close()
