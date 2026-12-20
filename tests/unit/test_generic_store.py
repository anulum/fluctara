# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Generic Store
"""Tests for GenericStore model and PersistentEngineMixin."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.field_seal import PHISealKeyUnset
from fluctara.db.models import Base, GenericStore
from fluctara.db.persistent import PersistentEngineMixin
from fluctara.protocols.template_persistence import TemplateSessionStore
from tests.orm_session_support import owned_session
from tests.unit._optional import must


def _make_db() -> Session:
    """Create an in-memory SQLite DB with all tables."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return owned_session(engine)


class _TestEngine(PersistentEngineMixin):
    """Minimal engine for testing the mixin."""

    _engine_name = "test_engine"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)


class _SealedTestEngine(PersistentEngineMixin):
    """Engine that opts into PHI at-rest sealing (``_seal_at_rest``)."""

    _engine_name = "sealed_test_engine"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)


# --- GenericStore model tests ---


def test_generic_store_create() -> None:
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


def test_generic_store_query_by_engine() -> None:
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


def test_mixin_store_and_load_db() -> None:
    db = _make_db()
    eng = _TestEngine(db=db)
    eng._store("item", "x1", {"name": "alpha", "value": 42})
    result = eng._load("item", "x1")
    assert result is not None
    assert result["name"] == "alpha"
    assert result["value"] == 42
    db.close()


def test_mixin_store_update_db() -> None:
    db = _make_db()
    eng = _TestEngine(db=db)
    eng._store("item", "x1", {"v": 1})
    eng._store("item", "x1", {"v": 2})
    result = eng._load("item", "x1")
    assert must(result)["v"] == 2
    count = db.query(GenericStore).count()
    assert count == 1  # upsert, not duplicate
    db.close()


def test_mixin_delete_db() -> None:
    db = _make_db()
    eng = _TestEngine(db=db)
    eng._store("item", "x1", {"v": 1})
    assert eng._delete("item", "x1") is True
    assert eng._load("item", "x1") is None
    assert eng._delete("item", "x1") is False
    db.close()


def test_mixin_list_entities_db() -> None:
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


def test_mixin_count_entities_db() -> None:
    db = _make_db()
    eng = _TestEngine(db=db)
    eng._store("widget", "w1", {"x": 1})
    eng._store("widget", "w2", {"x": 2})
    eng._store("gadget", "g1", {"x": 3})
    assert eng._count_entities("widget") == 2
    assert eng._count_entities("gadget") == 1
    db.close()


def test_mixin_load_nonexistent_db() -> None:
    db = _make_db()
    eng = _TestEngine(db=db)
    assert eng._load("item", "nonexistent") is None
    db.close()


# --- PersistentEngineMixin tests (in-memory fallback) ---


def test_mixin_store_and_load_mem() -> None:
    eng = _TestEngine(db=None)
    eng._store("item", "x1", {"name": "beta"})
    result = eng._load("item", "x1")
    assert result is not None
    assert result["name"] == "beta"


def test_mixin_delete_mem() -> None:
    eng = _TestEngine(db=None)
    eng._store("item", "x1", {"v": 1})
    assert eng._delete("item", "x1") is True
    assert eng._load("item", "x1") is None
    assert eng._delete("item", "x1") is False


def test_mixin_list_entities_mem() -> None:
    # Owner scoping in the fallback uses the user_id *argument* (mirroring the
    # GenericStore.user_id column), not a "user_id" key inside the payload.
    eng = _TestEngine(db=None)
    eng._store("item", "a", {"id": "a"}, user_id="u1")
    eng._store("item", "b", {"id": "b"}, user_id="u2")
    all_items = eng._list_entities("item")
    assert len(all_items) == 2
    u1_items = eng._list_entities("item", user_id="u1")
    assert len(u1_items) == 1


def test_mixin_count_entities_mem() -> None:
    eng = _TestEngine(db=None)
    eng._store("widget", "w1", {"x": 1})
    eng._store("widget", "w2", {"x": 2})
    assert eng._count_entities("widget") == 2


def test_mixin_list_limit() -> None:
    db = _make_db()
    eng = _TestEngine(db=db)
    for i in range(10):
        eng._store("item", f"i{i}", {"i": i})
    limited = eng._list_entities("item", limit=3)
    assert len(limited) == 3
    db.close()


def test_mixin_list_unbounded_with_limit_none_db() -> None:
    # limit=None returns every row — required wherever a silent cap would be
    # a correctness bug (a GDPR cascade, a statistic over all recorded rows).
    db = _make_db()
    eng = _TestEngine(db=db)
    for i in range(150):
        eng._store("item", f"i{i}", {"i": i})
    assert len(eng._list_entities("item", limit=None)) == 150
    db.close()


def test_mixin_list_unbounded_with_limit_none_mem() -> None:
    eng = _TestEngine(db=None)
    for i in range(150):
        eng._store("item", f"i{i}", {"i": i})
    assert len(eng._list_entities("item", limit=None)) == 150


def test_mixin_user_id_stored_in_db() -> None:
    db = _make_db()
    eng = _TestEngine(db=db)
    eng._store("item", "x1", {"v": 1}, user_id="u42")
    row = db.query(GenericStore).first()
    assert must(row).user_id == "u42"
    db.close()


# --- Upsert semantics & concurrency (the duplicate-row race fix) ---


def test_store_upsert_preserves_owner_when_user_id_omitted() -> None:
    """A second write without a user_id keeps the originally stored owner."""
    db = _make_db()
    eng = _TestEngine(db=db)
    eng._store("item", "x1", {"v": 1}, user_id="owner")
    eng._store("item", "x1", {"v": 2})  # no user_id
    row = db.query(GenericStore).filter_by(entity_id="x1").one()
    assert row.user_id == "owner"
    assert eng._load("item", "x1") == {"v": 2}
    db.close()


def test_store_upsert_overrides_owner_when_user_id_provided() -> None:
    """A second write with a new user_id reassigns the owner."""
    db = _make_db()
    eng = _TestEngine(db=db)
    eng._store("item", "x1", {"v": 1}, user_id="a")
    eng._store("item", "x1", {"v": 2}, user_id="b")
    row = db.query(GenericStore).filter_by(entity_id="x1").one()
    assert row.user_id == "b"
    db.close()


def test_concurrent_store_same_key_yields_exactly_one_row(tmp_path: Path) -> None:
    """Many threads writing the same key collapse to one row, not duplicates.

    The pre-fix query-then-add let concurrent sessions both miss the lookup and
    insert; the unique index plus upsert make every writer converge on one row.
    """
    engine = create_engine(sqlite_url_for_path(tmp_path / "gs.db"), connect_args={"timeout": 15})
    Base.metadata.create_all(engine)
    make_session = sessionmaker(bind=engine)

    workers = 12
    barrier = threading.Barrier(workers)
    errors: list[BaseException] = []
    err_lock = threading.Lock()

    def work(index: int) -> None:
        barrier.wait()
        session = make_session()
        try:
            _TestEngine(db=session)._store("item", "shared", {"writer": index})
        except BaseException as exc:  # noqa: BLE001 - record any thread failure
            with err_lock:
                errors.append(exc)
        finally:
            session.close()

    threads = [threading.Thread(target=work, args=(i,)) for i in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    verify = make_session()
    rows = (
        verify.query(GenericStore)
        .filter_by(engine="test_engine", entity_type="item", entity_id="shared")
        .all()
    )
    verify.close()
    engine.dispose()
    assert len(rows) == 1


def test_count_entities_filtered_by_user_db() -> None:
    """Counting in the DB honours the user_id filter."""
    db = _make_db()
    eng = _TestEngine(db=db)
    eng._store("item", "a", {"x": 1}, user_id="u1")
    eng._store("item", "b", {"x": 2}, user_id="u2")
    assert eng._count_entities("item", user_id="u1") == 1
    db.close()


def test_count_entities_filtered_by_user_mem() -> None:
    """Counting in the in-memory fallback honours the user_id argument."""
    eng = _TestEngine(db=None)
    eng._store("item", "a", {"x": 1}, user_id="u1")
    eng._store("item", "b", {"x": 2}, user_id="u2")
    assert eng._count_entities("item", user_id="u1") == 1


def test_mem_filters_ignore_other_entity_types() -> None:
    """List/count over the in-memory fallback skip keys of other entity types."""
    eng = _TestEngine(db=None)
    eng._store("item", "a", {"x": 1}, user_id="u1")
    eng._store("gadget", "g", {"x": 9}, user_id="u1")  # different type → skipped
    assert eng._count_entities("item", user_id="u1") == 1
    assert [r["x"] for r in eng._list_entities("item")] == [1]


def test_mem_owner_scoping_matches_db_argument_semantics() -> None:
    """Regression: the fallback scopes by the user_id argument, not payload data.

    Previously the in-memory path filtered on ``data["user_id"]`` while the DB
    path filtered on the GenericStore.user_id column, so an owner passed only as
    the argument (the normal call shape) was invisible to a fallback listing and
    a stray ``user_id`` inside the payload could leak an entity to the wrong
    owner. Both now key off the argument, exactly like the DB path.
    """
    eng = _TestEngine(db=None)
    # Owner via the argument, with a *misleading* user_id inside the payload.
    eng._store("item", "a", {"user_id": "impostor"}, user_id="real")
    assert [r for r in eng._list_entities("item", user_id="real")] == [{"user_id": "impostor"}]
    assert eng._list_entities("item", user_id="impostor") == []
    assert eng._count_entities("item", user_id="real") == 1
    assert eng._count_entities("item", user_id="impostor") == 0


def test_mem_store_without_user_id_preserves_prior_owner() -> None:
    """Fallback mirrors the upsert COALESCE: an omitted user_id keeps the owner."""
    eng = _TestEngine(db=None)
    eng._store("item", "a", {"v": 1}, user_id="owner")
    eng._store("item", "a", {"v": 2})  # no user_id → owner preserved
    assert eng._count_entities("item", user_id="owner") == 1
    assert eng._load("item", "a") == {"v": 2}


def test_mem_delete_clears_owner_index() -> None:
    """Deleting in the fallback drops the owner entry so a reused key re-scopes."""
    eng = _TestEngine(db=None)
    eng._store("item", "a", {"v": 1}, user_id="u1")
    assert eng._delete("item", "a") is True
    eng._store("item", "a", {"v": 2}, user_id="u2")
    assert eng._count_entities("item", user_id="u1") == 0
    assert eng._count_entities("item", user_id="u2") == 1


def test_commit_rolls_back_on_failure_and_session_stays_usable() -> None:
    """A failed commit undoes the upsert and leaves the same session usable."""
    with _make_db() as db:
        store = TemplateSessionStore(db)
        first = {"session_id": "x1", "user_id": "alice", "v": 1}
        second = {"session_id": "x2", "user_id": "alice", "v": 2}
        # The store executes its upsert first. The pending ORM insert collides
        # with that same logical key when commit flushes the unit of work.
        db.add(
            GenericStore(
                engine="protocol_templates",
                entity_type="session",
                entity_id="x1",
                user_id="alice",
            )
        )
        with (
            db.no_autoflush,
            pytest.raises(IntegrityError, match="UNIQUE constraint failed: generic_store"),
        ):
            store.save(first)
        assert db.is_active and not db.in_transaction()
        assert store.load("x1", "alice") is None
        store.save(second)
        assert store.load("x1", "alice") is None
        assert store.load("x2", "alice") == second


# --- PHI at-rest sealing (opt-in _seal_at_rest) ---


def test_sealed_store_encrypts_data_json_at_rest(monkeypatch: pytest.MonkeyPatch) -> None:
    """With a key, a sealed store writes ciphertext to data_json yet reads back plain."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "gs-phi-key")
    monkeypatch.delenv("FLUCTARA_PRODUCTION", raising=False)
    db = _make_db()
    eng = _SealedTestEngine(db=db)
    eng._store("session", "s1", {"patient": "alice", "transcript": "confidential"}, user_id="u1")
    row = db.query(GenericStore).filter_by(entity_id="s1").one()
    assert row.data_json.startswith("phi1:")
    assert "alice" not in row.data_json
    assert "confidential" not in row.data_json
    # Round-trips through every read path.
    assert eng._load("session", "s1") == {"patient": "alice", "transcript": "confidential"}
    assert eng._load_owned("session", "s1", "u1") == {
        "patient": "alice",
        "transcript": "confidential",
    }
    assert eng._list_entities("session", user_id="u1")[0]["patient"] == "alice"
    db.close()


def test_sealed_store_plaintext_fallback_without_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without a key (dev/test) a sealed store stores plaintext and still round-trips."""
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("FLUCTARA_PRODUCTION", raising=False)
    db = _make_db()
    eng = _SealedTestEngine(db=db)
    eng._store("session", "s1", {"hrv": 55}, user_id="u1")
    row = db.query(GenericStore).filter_by(entity_id="s1").one()
    assert not row.data_json.startswith("phi1:")
    assert eng._load("session", "s1") == {"hrv": 55}
    db.close()


def test_sealed_store_reads_legacy_plaintext_after_key_added(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A plaintext row written before a key existed is still readable once one does."""
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("FLUCTARA_PRODUCTION", raising=False)
    db = _make_db()
    _SealedTestEngine(db=db)._store("session", "s1", {"hrv": 60}, user_id="u1")
    # Key introduced later — the pre-existing plaintext row must still decode.
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "gs-phi-key")
    assert _SealedTestEngine(db=db)._load("session", "s1") == {"hrv": 60}
    db.close()


def test_sealed_store_fails_closed_in_production_without_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A PHI write in production without a key raises rather than persist plaintext."""
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    db = _make_db()
    eng = _SealedTestEngine(db=db)
    with pytest.raises(PHISealKeyUnset):
        eng._store("session", "s1", {"hrv": 60}, user_id="u1")
    assert db.query(GenericStore).count() == 0
    db.close()


def test_non_phi_store_is_never_sealed_even_with_key(monkeypatch: pytest.MonkeyPatch) -> None:
    """A default (_seal_at_rest False) store stays plaintext even when a key is set."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "gs-phi-key")
    db = _make_db()
    eng = _TestEngine(db=db)
    eng._store("item", "x1", {"v": 1})
    row = db.query(GenericStore).filter_by(entity_id="x1").one()
    assert not row.data_json.startswith("phi1:")
    assert '"v": 1' in row.data_json
    db.close()


def test_sealed_store_in_memory_fallback_stays_plaintext(monkeypatch: pytest.MonkeyPatch) -> None:
    """The db=None fallback holds plain dicts — sealing applies only to the DB backend."""
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "gs-phi-key")
    eng = _SealedTestEngine(db=None)
    eng._store("session", "s1", {"hrv": 70}, user_id="u1")
    assert eng._load("session", "s1") == {"hrv": 70}
    assert eng._load_owned("session", "s1", "u1") == {"hrv": 70}
