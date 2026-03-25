# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Tests for GenericStore model and PersistentEngineMixin."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import Base, GenericStore
from fluctara.db.persistent import PersistentEngineMixin


def _make_db() -> Session:
    """Create an in-memory SQLite DB with all tables."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


class _TestEngine(PersistentEngineMixin):
    """Minimal engine for testing the mixin."""

    _engine_name = "test_engine"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)


# --- GenericStore model tests ---


def test_generic_store_create():
    db = _make_db()
    row = GenericStore(
        engine="test",
        entity_type="widget",
        entity_id="w1",
        data_json='{"color": "blue"}',
    )
    db.add(row)
    db.commit()
    assert row.id is not None
    assert row.engine == "test"
    db.close()


def test_generic_store_query_by_engine():
    db = _make_db()
    for i in range(3):
        db.add(
            GenericStore(
                engine="eng_a",
                entity_type="item",
                entity_id=f"i{i}",
                data_json="{}",
            )
        )
    db.add(
        GenericStore(
            engine="eng_b",
            entity_type="item",
            entity_id="i0",
            data_json="{}",
        )
    )
    db.commit()
    count_a = db.query(GenericStore).filter(GenericStore.engine == "eng_a").count()
    count_b = db.query(GenericStore).filter(GenericStore.engine == "eng_b").count()
    assert count_a == 3
    assert count_b == 1
    db.close()


# --- PersistentEngineMixin tests (with DB) ---


def test_mixin_store_and_load_db():
    db = _make_db()
    eng = _TestEngine(db=db)
    eng._store("item", "x1", {"name": "alpha", "value": 42})
    result = eng._load("item", "x1")
    assert result is not None
    assert result["name"] == "alpha"
    assert result["value"] == 42
    db.close()


def test_mixin_store_update_db():
    db = _make_db()
    eng = _TestEngine(db=db)
    eng._store("item", "x1", {"v": 1})
    eng._store("item", "x1", {"v": 2})
    result = eng._load("item", "x1")
    assert result["v"] == 2
    count = db.query(GenericStore).count()
    assert count == 1  # upsert, not duplicate
    db.close()


def test_mixin_delete_db():
    db = _make_db()
    eng = _TestEngine(db=db)
    eng._store("item", "x1", {"v": 1})
    assert eng._delete("item", "x1") is True
    assert eng._load("item", "x1") is None
    assert eng._delete("item", "x1") is False
    db.close()


def test_mixin_list_entities_db():
    db = _make_db()
    eng = _TestEngine(db=db)
    eng._store("item", "a", {"id": "a"}, user_id="u1")
    eng._store("item", "b", {"id": "b"}, user_id="u1")
    eng._store("item", "c", {"id": "c"}, user_id="u2")
    all_items = eng._list_entities("item")
    assert len(all_items) == 3
    u1_items = eng._list_entities("item", user_id="u1")
    assert len(u1_items) == 2
    db.close()


def test_mixin_count_entities_db():
    db = _make_db()
    eng = _TestEngine(db=db)
    eng._store("widget", "w1", {"x": 1})
    eng._store("widget", "w2", {"x": 2})
    eng._store("gadget", "g1", {"x": 3})
    assert eng._count_entities("widget") == 2
    assert eng._count_entities("gadget") == 1
    db.close()


def test_mixin_load_nonexistent_db():
    db = _make_db()
    eng = _TestEngine(db=db)
    assert eng._load("item", "nonexistent") is None
    db.close()


# --- PersistentEngineMixin tests (in-memory fallback) ---


def test_mixin_store_and_load_mem():
    eng = _TestEngine(db=None)
    eng._store("item", "x1", {"name": "beta"})
    result = eng._load("item", "x1")
    assert result is not None
    assert result["name"] == "beta"


def test_mixin_delete_mem():
    eng = _TestEngine(db=None)
    eng._store("item", "x1", {"v": 1})
    assert eng._delete("item", "x1") is True
    assert eng._load("item", "x1") is None
    assert eng._delete("item", "x1") is False


def test_mixin_list_entities_mem():
    eng = _TestEngine(db=None)
    eng._store("item", "a", {"id": "a", "user_id": "u1"})
    eng._store("item", "b", {"id": "b", "user_id": "u2"})
    all_items = eng._list_entities("item")
    assert len(all_items) == 2
    u1_items = eng._list_entities("item", user_id="u1")
    assert len(u1_items) == 1


def test_mixin_count_entities_mem():
    eng = _TestEngine(db=None)
    eng._store("widget", "w1", {"x": 1})
    eng._store("widget", "w2", {"x": 2})
    assert eng._count_entities("widget") == 2


def test_mixin_list_limit():
    db = _make_db()
    eng = _TestEngine(db=db)
    for i in range(10):
        eng._store("item", f"i{i}", {"i": i})
    limited = eng._list_entities("item", limit=3)
    assert len(limited) == 3
    db.close()


def test_mixin_user_id_stored_in_db():
    db = _make_db()
    eng = _TestEngine(db=db)
    eng._store("item", "x1", {"v": 1}, user_id="u42")
    row = db.query(GenericStore).first()
    assert row.user_id == "u42"
    db.close()
