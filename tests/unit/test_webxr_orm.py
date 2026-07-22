# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test WebXR ORM
"""Tests for the persistence-backed XR store behind ``/api/v1/webxr``.

Covers the owner-scoped session lifecycle (create/get/list/end with the
foreign-caller-equals-missing ``None`` contract) and the shared room
lifecycle (create/get/list/join/leave with the not-found returns). Uses the
in-memory backend (``db=None``); the DB backend and restart survival are
pinned in ``tests/integration/test_webxr_persistence.py``.
"""

from __future__ import annotations

from fluctara.webxr.orm_sessions import ORMXRSessionStore
from tests.unit._optional import must


def _eng() -> ORMXRSessionStore:
    return ORMXRSessionStore(db=None)


class TestSessions:
    def test_create_returns_the_wire_record(self) -> None:
        eng = _eng()
        s = eng.create_session("immersive_vr", "alice")
        assert s["session_type"] == "immersive_vr"
        assert s["status"] == "active"
        assert s["audio_sources"] == []
        assert len(s["session_id"]) == 12

    def test_get_is_owner_scoped_without_existence_oracle(self) -> None:
        eng = _eng()
        sid = eng.create_session("immersive_vr", "alice")["session_id"]
        assert eng.get_session(sid, "alice") is not None
        # A foreign caller and a missing id are indistinguishable.
        assert eng.get_session(sid, "mallory") is None
        assert eng.get_session("nope", "alice") is None

    def test_list_returns_only_the_callers_sessions(self) -> None:
        eng = _eng()
        eng.create_session("immersive_vr", "alice")
        eng.create_session("augmented_reality", "bob")
        sessions = eng.list_sessions("alice")
        assert len(sessions) == 1
        assert sessions[0]["session_type"] == "immersive_vr"

    def test_end_flips_status_for_the_owner_only(self) -> None:
        eng = _eng()
        sid = eng.create_session("immersive_vr", "alice")["session_id"]
        assert eng.end_session(sid, "mallory") is None
        assert must(eng.get_session(sid, "alice"))["status"] == "active"
        ended = eng.end_session(sid, "alice")
        assert must(ended)["status"] == "ended"
        assert must(eng.get_session(sid, "alice"))["status"] == "ended"

    def test_end_missing(self) -> None:
        assert _eng().end_session("nope", "alice") is None


class TestRooms:
    def test_create_get_list(self) -> None:
        eng = _eng()
        room = eng.create_room("VR Lab")
        assert room["room_name"] == "VR Lab"
        assert room["participants"] == []
        assert eng.get_room(room["room_id"]) == room
        assert len(eng.list_rooms()) == 1

    def test_get_missing(self) -> None:
        assert _eng().get_room("nope") is None

    def test_join_and_leave_mutate_participants(self) -> None:
        eng = _eng()
        rid = eng.create_room("VR Lab")["room_id"]
        assert must(eng.join_room(rid, "s1"))["participants"] == ["s1"]
        # Joins are recorded verbatim (no dedup) — the route contract.
        assert must(eng.join_room(rid, "s1"))["participants"] == ["s1", "s1"]
        assert must(eng.leave_room(rid, "s1"))["participants"] == ["s1"]
        # Leaving with an unknown session is a no-op, not an error.
        assert must(eng.leave_room(rid, "ghost"))["participants"] == ["s1"]

    def test_join_and_leave_missing_room(self) -> None:
        eng = _eng()
        assert eng.join_room("nope", "s1") is None
        assert eng.leave_room("nope", "s1") is None
