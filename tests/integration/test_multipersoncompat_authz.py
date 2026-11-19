# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multi-person Session Compat Route Authorisation Tests
"""Membership authorisation for the /api/v2/multiperson/* room reads.

A room's read envelope carries the join code (the room's access credential) and
every participant's biometrics (heart rate, HRV, EEG, GSR — health data). The
room read and the group-coherence read originally had no membership check, so
any authenticated caller could read a room by id — harvesting the join code and
the participants' biometrics without ever joining. These tests drive a leader,
a joined member, and a non-member outsider, and confirm the outsider is refused
(404, identical to a missing room) while members read normally. The leader-only
lifecycle guards and self-only biometric update are also exercised as regression.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.db.engine import get_session, init_db
from fluctara.db.models import GenericStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _client(db_url: str, user_id: str) -> TestClient:
    init_db(db_url)
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


def _as(user_id: str) -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture(scope="module")
def db_url(tmp_path_factory: pytest.TempPathFactory) -> str:
    db_path = tmp_path_factory.mktemp("multiperson-authz") / "multiperson.sqlite"
    return f"sqlite:///{db_path}"


@pytest.fixture(scope="module")
def leader(db_url: str) -> Iterator[TestClient]:
    c = _client(db_url, "leader")
    try:
        yield c
    finally:
        c.close()


@pytest.fixture(autouse=True)
def _biometric_choice_given(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests exercise rooms; the biometric choice has its own tests."""
    monkeypatch.setattr(
        "fluctara.api.v1.multipersoncompat.require_biometric_choice", lambda user_id: None
    )


@pytest.fixture(autouse=True)
def reset_state() -> None:
    db = get_session()
    try:
        db.query(GenericStore).filter(GenericStore.engine == "multiperson_compat").delete()
        db.commit()
    finally:
        db.close()


def _create_room(caller: TestClient) -> dict[str, Any]:
    r = caller.post(
        "/api/v2/multiperson/rooms",
        json={"name": "Private room", "username": "leader", "max_participants": 5},
    )
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def _join(caller: TestClient, join_code: str, username: str) -> None:
    r = caller.post(
        f"/api/v2/multiperson/rooms/join/{join_code}",
        json={"username": username},
    )
    assert r.status_code == 200, r.text


def _submit_biometrics(caller: TestClient, room_id: str) -> None:
    r = caller.post(
        f"/api/v2/multiperson/rooms/{room_id}/biometrics",
        json={"heart_rate": 61.0, "hrv": 88.0, "eeg_alpha": 42.0, "gsr": 3.3},
    )
    assert r.status_code == 200, r.text


class TestRoomReadIsMemberOnly:
    def test_outsider_cannot_read_room(self, leader: TestClient) -> None:
        room = _create_room(leader)
        _submit_biometrics(leader, room["id"])
        # An outsider must not obtain the join code or the participants' biometrics.
        r = _as("outsider").get(f"/api/v2/multiperson/rooms/{room['id']}")
        assert r.status_code == 404

    def test_outsider_cannot_read_coherence(self, leader: TestClient) -> None:
        room = _create_room(leader)
        _submit_biometrics(leader, room["id"])
        r = _as("outsider").get(f"/api/v2/multiperson/rooms/{room['id']}/coherence")
        assert r.status_code == 404

    def test_leader_and_joined_member_can_read(self, leader: TestClient) -> None:
        room = _create_room(leader)
        bob = _as("bob")
        _join(bob, room["join_code"], "bob")
        for member in (leader, bob):
            assert member.get(f"/api/v2/multiperson/rooms/{room['id']}").status_code == 200
            assert (
                member.get(f"/api/v2/multiperson/rooms/{room['id']}/coherence").status_code == 200
            )

    def test_member_who_left_can_no_longer_read(self, leader: TestClient) -> None:
        room = _create_room(leader)
        bob = _as("bob")
        _join(bob, room["join_code"], "bob")
        assert bob.get(f"/api/v2/multiperson/rooms/{room['id']}").status_code == 200
        bob.post(f"/api/v2/multiperson/rooms/{room['id']}/leave")
        # Having left, bob is an outsider again.
        assert bob.get(f"/api/v2/multiperson/rooms/{room['id']}").status_code == 404


class TestLeaderOnlyLifecycleRegression:
    def test_non_leader_cannot_control_session(self, leader: TestClient) -> None:
        room = _create_room(leader)
        rid = room["id"]
        bob = _as("bob")
        _join(bob, room["join_code"], "bob")
        assert bob.post(f"/api/v2/multiperson/rooms/{rid}/start").status_code == 403
        assert bob.post(f"/api/v2/multiperson/rooms/{rid}/pause").status_code == 403
        assert bob.post(f"/api/v2/multiperson/rooms/{rid}/end").status_code == 403
        assert (
            bob.put(
                f"/api/v2/multiperson/rooms/{rid}/sync-mode",
                params={"sync_mode": "democratic"},
            ).status_code
            == 403
        )


class TestBiometricsAreSelfOnly:
    def test_biometrics_update_the_calling_participant_only(self, leader: TestClient) -> None:
        room = _create_room(leader)
        rid = room["id"]
        bob = _as("bob")
        _join(bob, room["join_code"], "bob")
        _submit_biometrics(bob, rid)
        # The leader read shows bob's biometrics attached to bob, the leader's own
        # still empty — neither can write into the other's slot.
        participants = {
            p["id"]: p["biometrics"]
            for p in leader.get(f"/api/v2/multiperson/rooms/{rid}").json()["participants"]
        }
        assert participants["bob"] is not None
        assert participants["leader"] is None


class TestNonMemberSeesMissingRoom:
    """A non-member is refused as a missing room (404) on every room-scoped route.

    The lifecycle guards previously answered a non-member with 403 (`_require_leader`),
    leave with 200 `{"left": false}`, and biometrics with 400 — each confirming the
    room exists behind its unguessable id. Membership is now checked first, so a
    non-member is indistinguishable from a missing room (no existence oracle), while
    a *member* who is not the leader still, correctly, gets 403 (asserted in
    `TestLeaderOnlyLifecycleRegression`).
    """

    def test_non_member_write_routes_all_404(self, leader: TestClient) -> None:
        room = _create_room(leader)
        rid = room["id"]
        outsider = _as("outsider")
        assert outsider.post(f"/api/v2/multiperson/rooms/{rid}/leave").status_code == 404
        assert outsider.post(f"/api/v2/multiperson/rooms/{rid}/start").status_code == 404
        assert outsider.post(f"/api/v2/multiperson/rooms/{rid}/pause").status_code == 404
        assert outsider.post(f"/api/v2/multiperson/rooms/{rid}/end").status_code == 404
        assert (
            outsider.put(
                f"/api/v2/multiperson/rooms/{rid}/sync-mode",
                params={"sync_mode": "democratic"},
            ).status_code
            == 404
        )
        assert (
            outsider.post(
                f"/api/v2/multiperson/rooms/{rid}/biometrics",
                json={"heart_rate": 60.0},
            ).status_code
            == 404
        )

    def test_non_member_response_matches_a_genuinely_missing_room(self, leader: TestClient) -> None:
        room = _create_room(leader)
        outsider = _as("outsider")
        foreign = outsider.post(f"/api/v2/multiperson/rooms/{room['id']}/start")
        missing = outsider.post("/api/v2/multiperson/rooms/room_absent0000/start")
        assert foreign.status_code == missing.status_code == 404
        assert foreign.json() == missing.json()
