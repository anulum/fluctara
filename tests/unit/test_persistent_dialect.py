# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Persistent Dialect Dispatch
"""Tests for the dialect-dispatching GenericStore upsert.

The upsert must emit the INSERT flavour matching the bound database (SQLite
or PostgreSQL share the ``on_conflict_do_update`` API) and refuse any other
dialect loudly instead of emitting foreign syntax.
"""

from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from fluctara.db.models import Base
from fluctara.db.persistent import PersistentEngineMixin


class _Store(PersistentEngineMixin):
    _engine_name = "dialect_test"

    def __init__(self, db: Session | None = None) -> None:
        self._init_persistent(db)


@pytest.fixture()
def sqlite_session() -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


class TestUpsertDialectDispatch:
    def test_sqlite_session_selects_sqlite_insert(self, sqlite_session: Session) -> None:
        store = _Store(sqlite_session)
        assert store._upsert_insert() is sqlite_insert

    def test_postgresql_dialect_selects_postgresql_insert(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        store = _Store()
        monkeypatch.setattr(
            store,
            "_db",
            SimpleNamespace(
                get_bind=lambda: SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
            ),
        )
        assert store._upsert_insert() is postgresql_insert

    def test_unsupported_dialect_raises(self, monkeypatch: pytest.MonkeyPatch) -> None:
        store = _Store()
        monkeypatch.setattr(
            store,
            "_db",
            SimpleNamespace(
                get_bind=lambda: SimpleNamespace(dialect=SimpleNamespace(name="mysql"))
            ),
        )
        with pytest.raises(RuntimeError, match="sqlite and postgresql, not 'mysql'"):
            store._upsert_insert()

    def test_memory_mode_raises_without_session(self) -> None:
        store = _Store()
        with pytest.raises(RuntimeError, match="requires a database session"):
            store._upsert_insert()

    def test_sqlite_upsert_round_trip_still_works(self, sqlite_session: Session) -> None:
        # Regression guard: the dispatch refactor must not change SQLite
        # behaviour — insert, conflict-update, and owner COALESCE intact.
        store = _Store(sqlite_session)
        store._store("item", "a", {"v": 1}, user_id="alice")
        store._store("item", "a", {"v": 2}, user_id=None)
        loaded = store._load("item", "a")
        assert loaded == {"v": 2}
        rows = store._list_entities("item", user_id="alice")
        assert len(rows) == 1
