# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Session Store

from __future__ import annotations

import sqlite3
from pathlib import Path

from fluctara.db.sessions import SessionStore


def test_create_session() -> None:
    store = SessionStore()
    s = store.create(protocol_id="instant_calm")
    assert s.id is not None
    assert s.protocol_id == "instant_calm"
    assert s.duration_s == 0.0


def test_get_session() -> None:
    store = SessionStore()
    created = store.create(protocol_id="deep_sleep")
    fetched = store.get(created.id)
    assert fetched is not None
    assert fetched.id == created.id
    assert fetched.protocol_id == "deep_sleep"


def test_get_nonexistent() -> None:
    store = SessionStore()
    assert store.get("nonexistent") is None


def test_list_recent() -> None:
    store = SessionStore()
    for i in range(5):
        store.create(protocol_id=f"proto_{i}")
    sessions = store.list_recent(limit=3)
    assert len(sessions) == 3


def test_list_recent_for_user_scopes_to_owner() -> None:
    store = SessionStore()
    store.create(protocol_id="a", user_id="alice")
    store.create(protocol_id="b", user_id="alice")
    store.create(protocol_id="c", user_id="bob")
    store.create(protocol_id="legacy")  # unattributed (user_id is None)

    alice = store.list_recent_for_user("alice")
    assert {s.protocol_id for s in alice} == {"a", "b"}
    assert all(s.user_id == "alice" for s in alice)
    # Bob sees only his own; the unattributed/legacy session is excluded for all.
    assert {s.protocol_id for s in store.list_recent_for_user("bob")} == {"c"}
    assert store.list_recent_for_user("nobody") == []


def test_list_recent_for_user_honours_limit() -> None:
    store = SessionStore()
    for i in range(5):
        store.create(protocol_id=f"p{i}", user_id="alice")
    assert len(store.list_recent_for_user("alice", limit=2)) == 2


def test_update_session() -> None:
    store = SessionStore()
    s = store.create(protocol_id="zen_meditation")
    updated = store.update(s.id, duration_s=300.0, evs_grade="B", evs_avg=72.5)
    assert updated is not None
    assert updated.duration_s == 300.0
    assert updated.evs_grade == "B"
    assert updated.evs_avg == 72.5


def test_update_state() -> None:
    store = SessionStore()
    s = store.create()
    updated = store.update(s.id, state={"phase": "active", "step": 42})
    assert updated is not None
    assert updated.state["phase"] == "active"
    assert updated.state["step"] == 42


def test_update_nonexistent() -> None:
    store = SessionStore()
    assert store.update("nonexistent", duration_s=1.0) is None


def test_delete_session() -> None:
    store = SessionStore()
    s = store.create()
    assert store.delete(s.id) is True
    assert store.get(s.id) is None


def test_delete_nonexistent() -> None:
    store = SessionStore()
    assert store.delete("nonexistent") is False


def test_to_dict() -> None:
    store = SessionStore()
    s = store.create(protocol_id="deep_focus", state={"key": "val"})
    d = store.to_dict(s)
    assert d["protocol_id"] == "deep_focus"
    assert d["state"] == {"key": "val"}
    assert "id" in d


def test_update_persists_evs_peak_and_avg() -> None:
    """update() writes the optional evs_avg/evs_peak fields when supplied."""
    store = SessionStore()
    s = store.create()
    updated = store.update(s.id, evs_avg=0.82, evs_peak=0.95)
    assert updated is not None
    assert updated.evs_avg == 0.82
    assert updated.evs_peak == 0.95
    store.close()


def test_legacy_schema_without_user_id_is_migrated(tmp_path: Path) -> None:
    """A pre-attribution sessions table (no user_id) gains the column on open."""
    db = tmp_path / "legacy.db"
    raw = sqlite3.connect(db)
    raw.execute(
        "CREATE TABLE sessions (id TEXT PRIMARY KEY, created_at TEXT, updated_at TEXT, "
        "protocol_id TEXT, duration_s REAL, evs_grade TEXT, evs_avg REAL, evs_peak REAL, "
        "state_json TEXT)"
    )
    raw.commit()
    raw.close()

    store = SessionStore(str(db))
    cols = {r[1] for r in store._conn.execute("PRAGMA table_info(sessions)")}
    assert "user_id" in cols
    s = store.create(user_id="u1")
    fetched = store.get(s.id)
    assert fetched is not None
    assert fetched.user_id == "u1"
    assert [x.id for x in store.list_recent_for_user("u1")] == [s.id]
    store.close()
