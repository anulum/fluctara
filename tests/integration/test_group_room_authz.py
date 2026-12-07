# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Group Room Authz
"""Two-token authorisation tests for the ``/api/v1/sessions/group`` room routes.

A group room is a multi-party resource — a host plus a joined-participant
roster. Reading the roster (``GET /rooms/{id}``), reading the aggregate EVS
(``GET /rooms/{id}/evs``) and ending a session (``POST /rooms/{id}/end``) must
be confined to a member (the host or a joined participant). Before the fix an
authenticated outsider could read any circle's participant list by room id, read
its EVS and terminate a live session it never joined. A non-member is answered
exactly as a missing room is (the ``{"error": "Room not found"}`` body / a null
average), so membership is not turned into an existence oracle.

These use two real bearer tokens against one app so the ORM-backed
``GroupRoomManager`` is exercised across accounts; each test runs on an
isolated StaticPool database, so no room can leak between tests.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    """Each test starts from an empty room store (isolated StaticPool database)."""
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _as(uid: str) -> TestClient:
    client = TestClient(_app)
    client.headers.update({"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"})
    return client


def _host_room(host: TestClient, *, max_participants: int = 5) -> str:
    r = host.post("/api/v1/sessions/group/rooms", json={"max_participants": max_participants})
    assert r.status_code == 200
    return str(r.json()["room_id"])


def _join_by_code(host: TestClient, guest: TestClient, rid: str, name: str) -> Any:
    """Join with the code the host sees: a room id alone admits only the invited."""
    code = host.get(f"/api/v1/sessions/group/rooms/{rid}").json()["join_code"]
    return guest.post(
        "/api/v1/sessions/group/rooms/join", json={"code": code, "display_name": name}
    )


class TestRosterConfinement:
    def test_outsider_cannot_read_roster(self) -> None:
        alice, carol, bob = _as("r_alice"), _as("r_carol"), _as("r_bob")
        rid = _host_room(alice)
        joined = _join_by_code(alice, carol, rid, "Carol")
        assert joined.json()["room_id"] == rid
        # Bob neither hosts nor joined — the roster (and Carol's membership) is hidden.
        r = bob.get(f"/api/v1/sessions/group/rooms/{rid}")
        assert r.status_code == 200
        assert r.json() == {"error": "Room not found"}
        assert "participants" not in r.json()

    def test_outsider_read_is_indistinguishable_from_missing(self) -> None:
        alice, bob = _as("r2_alice"), _as("r2_bob")
        rid = _host_room(alice)
        foreign = bob.get(f"/api/v1/sessions/group/rooms/{rid}")
        missing = bob.get("/api/v1/sessions/group/rooms/nonexistent_r2")
        assert foreign.json() == missing.json() == {"error": "Room not found"}

    def test_outsider_cannot_read_evs(self) -> None:
        alice, bob = _as("r3_alice"), _as("r3_bob")
        rid = _host_room(alice)
        foreign = bob.get(f"/api/v1/sessions/group/rooms/{rid}/evs")
        missing = bob.get("/api/v1/sessions/group/rooms/nonexistent_r3/evs")
        assert foreign.status_code == 200
        assert foreign.json() == missing.json() == {"evs_avg": None}


class TestEndConfinement:
    def test_outsider_cannot_end_live_session(self) -> None:
        alice, bob = _as("e_alice"), _as("e_bob")
        rid = _host_room(alice)
        assert alice.post(f"/api/v1/sessions/group/rooms/{rid}/start").json()["started"] is True
        # Bob tries to terminate a session he never joined.
        r = bob.post(f"/api/v1/sessions/group/rooms/{rid}/end")
        assert r.status_code == 200
        assert r.json() == {"error": "Room not found"}
        # Alice's session is untouched — still active, not ended.
        after = alice.get(f"/api/v1/sessions/group/rooms/{rid}")
        assert after.json()["status"] == "active"


class TestMemberAccess:
    def test_host_reads_and_ends_own_room(self) -> None:
        alice = _as("m_alice")
        rid = _host_room(alice)
        read = alice.get(f"/api/v1/sessions/group/rooms/{rid}")
        assert read.json()["room_id"] == rid
        assert read.json()["host_user_id"] == "m_alice"
        ended = alice.post(f"/api/v1/sessions/group/rooms/{rid}/end")
        assert ended.json()["status"] == "ended"

        from fluctara.api.v1.groupsessions import _suite
        from fluctara.sessions.group import GroupRoom, GroupRoomManager

        class _DeleteOnEndManager(GroupRoomManager):
            def end_room(self, room_id: str) -> GroupRoom | None:
                self.delete_room(room_id, "m_alice")
                return super().end_room(room_id)

        def _override_suite() -> Iterator[GroupRoomManager]:
            db = _TestSession()
            try:
                yield _DeleteOnEndManager(db=db)
            finally:
                db.close()

        raced_rid = _host_room(alice)
        _app.dependency_overrides[_suite] = _override_suite
        try:
            raced_end = alice.post(f"/api/v1/sessions/group/rooms/{raced_rid}/end")
            assert raced_end.status_code == 200
            assert raced_end.json() == {"error": "Room not found"}
        finally:
            _app.dependency_overrides.pop(_suite, None)

    def test_joined_participant_reads_and_leaves_but_cannot_end(self) -> None:
        """A participant reads the room and may leave; ending it for everyone is the host's."""
        alice, carol = _as("m2_alice"), _as("m2_carol")
        rid = _host_room(alice)
        _join_by_code(alice, carol, rid, "Carol")
        read = carol.get(f"/api/v1/sessions/group/rooms/{rid}")
        assert read.json()["room_id"] == rid
        assert any(p["user_id"] == "m2_carol" for p in read.json()["participants"])
        assert carol.get(f"/api/v1/sessions/group/rooms/{rid}/evs").status_code == 200
        refused = carol.post(f"/api/v1/sessions/group/rooms/{rid}/end")
        assert refused.json() == {"error": "Only the host can end the room; leave instead"}
        assert alice.get(f"/api/v1/sessions/group/rooms/{rid}").json()["status"] == "waiting"
        left = carol.post(f"/api/v1/sessions/group/rooms/{rid}/leave")
        assert left.json() == {"left": True, "status": "waiting"}
        roster = alice.get(f"/api/v1/sessions/group/rooms/{rid}").json()["participants"]
        assert all(p["user_id"] != "m2_carol" for p in roster)
        assert carol.post(f"/api/v1/sessions/group/rooms/{rid}/leave").json() == {
            "error": "Room not found"
        }

    def test_the_host_leaving_ends_the_room(self) -> None:
        """An explicit host leave ends the room; capacity stays within 2 to 10."""
        alice = _as("m3_alice")
        rid = _host_room(alice)
        assert alice.post(f"/api/v1/sessions/group/rooms/{rid}/leave").json() == {
            "left": True,
            "status": "ended",
        }
        assert alice.get(f"/api/v1/sessions/group/rooms/{rid}").json()["status"] == "ended"
        for size in (1, 11):
            too = alice.post("/api/v1/sessions/group/rooms", json={"max_participants": size})
            assert too.status_code == 422


class TestUnauthenticated:
    def test_member_gated_routes_require_auth(self) -> None:
        anon = TestClient(_app)
        rid = "any_room_id"
        assert anon.get(f"/api/v1/sessions/group/rooms/{rid}").status_code == 401
        assert anon.get(f"/api/v1/sessions/group/rooms/{rid}/evs").status_code == 401
        assert anon.post(f"/api/v1/sessions/group/rooms/{rid}/end").status_code == 401
