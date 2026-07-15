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


def test_init_db_resolves_full_url_from_environment(
    tmp_path: Path, restore_engine: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    # FLUCTARA_DB_URL carries a complete SQLAlchemy URL and wins over the
    # path-only variable — a hardened service points the ORM store away from
    # its read-only working directory this way.
    target = tmp_path / "orm-url.db"
    monkeypatch.setenv("FLUCTARA_DB_URL", f"sqlite:///{target}")
    monkeypatch.setenv("FLUCTARA_ORM_DB_PATH", str(tmp_path / "ignored.db"))
    engine_mod.init_db()
    assert engine_mod._engine is not None
    assert engine_mod._engine.url.database == str(target)


def test_init_db_resolves_path_from_environment(
    tmp_path: Path, restore_engine: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "orm-path.db"
    monkeypatch.delenv("FLUCTARA_DB_URL", raising=False)
    monkeypatch.setenv("FLUCTARA_ORM_DB_PATH", str(target))
    engine_mod.init_db()
    assert engine_mod._engine is not None
    assert engine_mod._engine.url.database == str(target)


def test_init_db_explicit_url_beats_environment(
    tmp_path: Path, restore_engine: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    explicit = tmp_path / "explicit.db"
    monkeypatch.setenv("FLUCTARA_DB_URL", f"sqlite:///{tmp_path / 'env.db'}")
    engine_mod.init_db(f"sqlite:///{explicit}")
    assert engine_mod._engine is not None
    assert engine_mod._engine.url.database == str(explicit)


def test_init_db_falls_back_to_relative_dev_default(
    tmp_path: Path, restore_engine: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("FLUCTARA_DB_URL", raising=False)
    monkeypatch.delenv("FLUCTARA_ORM_DB_PATH", raising=False)
    monkeypatch.chdir(tmp_path)  # keep the created dev file out of the repo
    engine_mod.init_db()
    assert engine_mod._engine is not None
    assert engine_mod._engine.url.database == "fluctara.db"
