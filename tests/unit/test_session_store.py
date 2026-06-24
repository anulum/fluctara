# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Session Store

from __future__ import annotations

from fluctara.db.sessions import SessionStore


def test_create_session():
    store = SessionStore()
    s = store.create(protocol_id="instant_calm")
    assert s.id is not None
    assert s.protocol_id == "instant_calm"
    assert s.duration_s == 0.0


def test_get_session():
    store = SessionStore()
    created = store.create(protocol_id="deep_sleep")
    fetched = store.get(created.id)
    assert fetched is not None
    assert fetched.id == created.id
    assert fetched.protocol_id == "deep_sleep"


def test_get_nonexistent():
    store = SessionStore()
    assert store.get("nonexistent") is None


def test_list_recent():
    store = SessionStore()
    for i in range(5):
        store.create(protocol_id=f"proto_{i}")
    sessions = store.list_recent(limit=3)
    assert len(sessions) == 3


def test_list_recent_for_user_scopes_to_owner():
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


def test_list_recent_for_user_honours_limit():
    store = SessionStore()
    for i in range(5):
        store.create(protocol_id=f"p{i}", user_id="alice")
    assert len(store.list_recent_for_user("alice", limit=2)) == 2


def test_update_session():
    store = SessionStore()
    s = store.create(protocol_id="zen_meditation")
    updated = store.update(s.id, duration_s=300.0, evs_grade="B", evs_avg=72.5)
    assert updated is not None
    assert updated.duration_s == 300.0
    assert updated.evs_grade == "B"
    assert updated.evs_avg == 72.5


def test_update_state():
    store = SessionStore()
    s = store.create()
    updated = store.update(s.id, state={"phase": "active", "step": 42})
    assert updated is not None
    assert updated.state["phase"] == "active"
    assert updated.state["step"] == 42


def test_update_nonexistent():
    store = SessionStore()
    assert store.update("nonexistent", duration_s=1.0) is None


def test_delete_session():
    store = SessionStore()
    s = store.create()
    assert store.delete(s.id) is True
    assert store.get(s.id) is None


def test_delete_nonexistent():
    store = SessionStore()
    assert store.delete("nonexistent") is False


def test_to_dict():
    store = SessionStore()
    s = store.create(protocol_id="deep_focus", state={"key": "val"})
    d = store.to_dict(s)
    assert d["protocol_id"] == "deep_focus"
    assert d["state"] == {"key": "val"}
    assert "id" in d
