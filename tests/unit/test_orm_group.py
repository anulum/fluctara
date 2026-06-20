# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test ORM Group Session
"""Tests for the ORM-backed group session manager.

Covers room creation defaulting to the waiting state, the full waiting →
active → ended lifecycle, the not-found returns on start/end/get, the
wrong-host and already-started start guards, the persisted room detail
fields, active-room listing that excludes ended rooms with limit handling,
and a create/query timing budget. Each test runs against a fresh in-memory
SQLite database.
"""

from __future__ import annotations

import time

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import Base
from fluctara.sessions.orm_group import ORMGroupSessionManager


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


class TestORMGroupSession:
    def test_create_room_defaults_to_waiting(self):
        room = ORMGroupSessionManager(db=_db()).create_room("u1", "p1")
        assert room["host_user_id"] == "u1"
        assert room["protocol_id"] == "p1"
        assert room["status"] == "waiting"

    def test_full_lifecycle(self):
        mgr = ORMGroupSessionManager(db=_db())
        rid = mgr.create_room("u1", "p1")["room_id"]
        assert mgr.start_room(rid, "u1") is True
        assert mgr.get_room(rid)["status"] == "active"
        assert mgr.end_room(rid)["status"] == "ended"

    def test_start_room_not_found(self):
        assert ORMGroupSessionManager(db=_db()).start_room("bad", "u") is False

    def test_start_room_wrong_host(self):
        mgr = ORMGroupSessionManager(db=_db())
        room = mgr.create_room("u1")
        assert mgr.start_room(room["room_id"], "u2") is False

    def test_start_room_not_waiting(self):
        mgr = ORMGroupSessionManager(db=_db())
        room = mgr.create_room("u1")
        mgr.start_room(room["room_id"], "u1")
        assert mgr.start_room(room["room_id"], "u1") is False

    def test_end_room_not_found(self):
        assert ORMGroupSessionManager(db=_db()).end_room("bad") is None

    def test_get_room_not_found(self):
        assert ORMGroupSessionManager(db=_db()).get_room("bad") is None

    def test_get_room_details(self):
        mgr = ORMGroupSessionManager(db=_db())
        room = mgr.create_room("u1", "p1", max_participants=5)
        details = mgr.get_room(room["room_id"])
        assert details["max_participants"] == 5
        assert details["created_at"] is not None

    def test_list_active_excludes_ended(self):
        mgr = ORMGroupSessionManager(db=_db())
        waiting = mgr.create_room("u1")
        active = mgr.create_room("u2")
        mgr.start_room(active["room_id"], "u2")
        ended = mgr.create_room("u3")
        mgr.start_room(ended["room_id"], "u3")
        mgr.end_room(ended["room_id"])
        ids = {r["room_id"] for r in mgr.list_active()}
        assert waiting["room_id"] in ids
        assert active["room_id"] in ids
        assert ended["room_id"] not in ids

    def test_list_active_respects_limit(self):
        mgr = ORMGroupSessionManager(db=_db())
        for i in range(5):
            mgr.create_room(f"u{i}")
        assert len(mgr.list_active(limit=3)) == 3


class TestORMGroupPerformance:
    """Room creation and lookup persist to SQLAlchemy on the live-session path."""

    def test_create_and_query_budget(self):
        mgr = ORMGroupSessionManager(db=_db())
        start = time.perf_counter()
        for i in range(300):
            room = mgr.create_room(f"u{i}", "p1")
            mgr.get_room(room["room_id"])
        mgr.list_active(limit=20)
        elapsed = time.perf_counter() - start
        assert elapsed < 2.0, f"orm group too slow: {elapsed:.3f}s"
