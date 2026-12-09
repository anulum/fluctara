# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM identity bridge tests
"""Tests for the shadow-row identity bridge between the auth and ORM stores."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy.orm import Session

from fluctara.db import engine as engine_mod
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import User as ORMUser
from fluctara.platform import user_store_provider as provider
from fluctara.platform.orm_identity import ensure_orm_user


@pytest.fixture
def db(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> Iterator[Session]:
    """An isolated ORM session backed by a throwaway SQLite file."""
    saved_engine = engine_mod._engine
    saved_factory = engine_mod._SessionLocal
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "fluctara.db"))
    provider.reset_user_store()
    engine_mod.init_db(sqlite_url_for_path(tmp_path / "fluctara.db"))
    session = engine_mod.get_session()
    try:
        yield session
    finally:
        session.close()
        engine_mod._engine = saved_engine
        engine_mod._SessionLocal = saved_factory
        provider.reset_user_store()


def test_creates_a_shadow_row_from_the_auth_store(db: Session) -> None:
    user = provider.get_user_store().create_user("a@b.c", "Ada", "password123")
    ensure_orm_user(db, user.id)

    row = db.get(ORMUser, user.id)
    assert row is not None
    assert row.email == "a@b.c"
    assert row.display_name == "Ada"
    # The auth store stays the sole credential authority — no hash is copied.
    assert row.password_hash == ""


def test_is_idempotent(db: Session) -> None:
    user = provider.get_user_store().create_user("a@b.c", "Ada", "password123")
    ensure_orm_user(db, user.id)
    ensure_orm_user(db, user.id)
    assert db.query(ORMUser).filter(ORMUser.id == user.id).count() == 1


def test_synthesises_identity_for_an_unknown_user(db: Session) -> None:
    ensure_orm_user(db, "ghost123")
    row = db.get(ORMUser, "ghost123")
    assert row is not None
    assert row.email == "ghost123@users.fluctara.local"
    assert row.display_name == "ghost123"


def test_tolerates_a_concurrent_insert(db: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    # Pre-create the row, then force the insert path by hiding it from db.get so
    # the commit collides on the primary key and exercises the rollback branch.
    db.add(ORMUser(id="race1", email="race@b.c", display_name="Race", password_hash=""))
    db.commit()
    monkeypatch.setattr(db, "get", lambda *_args, **_kwargs: None)
    ensure_orm_user(db, "race1")  # must not raise
    monkeypatch.undo()
    assert db.get(ORMUser, "race1") is not None
