# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test WebXR ORM
"""Tests for the persistence-backed XR session store.

Covers room creation, lookup with the not-found return, listing and deletion,
and session start and end with the not-found return. Uses the in-memory backend
(db=None); no Rust path.
"""

from __future__ import annotations

from fluctara.webxr.orm_sessions import ORMXRSessionStore


def _eng() -> ORMXRSessionStore:
    return ORMXRSessionStore(db=None)


class TestRooms:
    def test_create_get_list_delete(self):
        eng = _eng()
        room = eng.create_room("VR Lab", "owner1", max_users=20)
        assert eng.get_room(room["room_id"])["max_users"] == 20
        assert len(eng.list_rooms()) == 1
        assert eng.delete_room(room["room_id"]) is True
        assert eng.get_room(room["room_id"]) is None

    def test_get_missing(self):
        assert _eng().get_room("nope") is None


class TestSessions:
    def test_start_end(self):
        eng = _eng()
        room = eng.create_room("VR Lab", "owner1")
        session = eng.start_session(room["room_id"], "u1")
        ended = eng.end_session(session["session_id"])
        assert ended["status"] == "ended"
        assert "ended_at" in ended

    def test_end_missing(self):
        assert _eng().end_session("nope") is None
