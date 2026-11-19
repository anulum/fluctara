# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multi-person Session Compat Routes Tests
"""Integration tests for the 11 /api/v2/multiperson/* compat routes.

Room membership is keyed by the bearer-token identity: the room creator is the
leader, a second authenticated caller (``_as("bob")``) is a distinct participant,
and the leader-only operations are authorised against the token — a path/query id
can no longer impersonate the leader or another participant.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.multipersoncompat import _MultipersonStore
from fluctara.db.engine import get_session, init_db
from fluctara.db.models import GenericStore
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.server import _AUTH_SECRET, create_app


def _make_client(db_url: str, user_id: str = "test_user") -> TestClient:
    init_db(db_url)
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


def _as(user_id: str) -> TestClient:
    # A distinct authenticated caller sharing the same (already-initialised) DB.
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture(scope="module")
def db_url(tmp_path_factory: pytest.TempPathFactory) -> str:
    db_path = tmp_path_factory.mktemp("multiperson-compat") / "multiperson.sqlite"
    return f"sqlite:///{db_path}"


@pytest.fixture(scope="module")
def client(db_url: str) -> Iterator[TestClient]:
    c = _make_client(db_url)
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


def _create_room(client: TestClient, name: str = "Group Focus") -> dict[str, Any]:
    r = client.post(
        "/api/v2/multiperson/rooms",
        json={
            "name": name,
            "username": "alice",
            "display_name": "Alice",
            "max_participants": 5,
            "sync_mode": "adaptive",
        },
    )
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def _leader_id(room_body: dict[str, Any]) -> str:
    participants: list[dict[str, Any]] = room_body["participants"]
    assert len(participants) >= 1
    leader_id: str = participants[0]["id"]
    return leader_id


class TestStatus:
    def test_status_is_operator_only(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """How many rooms run across the platform is operator state."""
        assert client.get("/api/v2/multiperson/status").status_code == 403
        monkeypatch.setenv(OPERATOR_ENV, "room-operator")
        body = _as("room-operator").get("/api/v2/multiperson/status").json()
        assert body["status"] == "ok"
        assert body["available"] is True
        assert body["active_rooms"] == 0

    def test_status_counts_active_rooms(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A created room counts until its leader ends it."""
        monkeypatch.setenv(OPERATOR_ENV, "room-operator")
        operator = _as("room-operator")
        room = _create_room(client)
        assert operator.get("/api/v2/multiperson/status").json()["active_rooms"] == 1
        client.post(f"/api/v2/multiperson/rooms/{room['id']}/end")
        assert operator.get("/api/v2/multiperson/status").json()["active_rooms"] == 0


class TestCreateRoom:
    def test_create_default(self, client: TestClient) -> None:
        body = _create_room(client)
        assert body["status"] == "ok"
        assert body["state"] == "waiting"
        assert body["sync_mode"] == "adaptive"
        assert body["max_participants"] == 5
        assert len(body["join_code"]) == 6

    def test_create_leader_is_token_user(self, client: TestClient) -> None:
        body = _create_room(client)
        assert _leader_id(body) == "test_user"
        assert body["participants"][0]["role"] == "leader"

    def test_create_invalid_sync_mode_falls_back(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/multiperson/rooms",
            json={
                "name": "x",
                "username": "alice",
                "sync_mode": "telepathic",
            },
        )
        assert r.status_code == 200
        # Falls back to adaptive
        assert r.json()["sync_mode"] == "adaptive"

    def test_create_empty_name(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/multiperson/rooms",
            json={"name": "", "username": "alice"},
        )
        assert r.status_code == 422

    def test_create_too_few_participants(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/multiperson/rooms",
            json={"name": "x", "max_participants": 1},
        )
        assert r.status_code == 422


class TestJoin:
    def test_join_success(self, client: TestClient) -> None:
        room = _create_room(client)
        code = room["join_code"]
        r = _as("bob").post(
            f"/api/v2/multiperson/rooms/join/{code}",
            json={"username": "bob", "display_name": "Bob"},
        )
        assert r.status_code == 200
        body = r.json()
        assert len(body["participants"]) == 2

    def test_join_lowercase_code(self, client: TestClient) -> None:
        room = _create_room(client)
        code = str(room["join_code"]).lower()
        r = _as("bob").post(
            f"/api/v2/multiperson/rooms/join/{code}",
            json={"username": "bob"},
        )
        assert r.status_code == 200

    def test_join_unknown_code(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/multiperson/rooms/join/NOPE99",
            json={"username": "bob"},
        )
        assert r.status_code == 404

    def test_join_room_full(self, client: TestClient) -> None:
        room = client.post(
            "/api/v2/multiperson/rooms",
            json={
                "name": "tiny",
                "username": "alice",
                "max_participants": 2,
            },
        ).json()
        code = room["join_code"]
        # Leader (test_user) + bob fills the 2-seat room; carol is rejected.
        _as("bob").post(
            f"/api/v2/multiperson/rooms/join/{code}",
            json={"username": "bob"},
        )
        r = _as("carol").post(
            f"/api/v2/multiperson/rooms/join/{code}",
            json={"username": "carol"},
        )
        assert r.status_code == 404

    def test_join_idempotent_for_same_token(self, client: TestClient) -> None:
        room = _create_room(client)
        code = room["join_code"]
        bob = _as("bob")
        bob.post(f"/api/v2/multiperson/rooms/join/{code}", json={"username": "bob"})
        # bob re-joins — the room still has exactly two participants.
        again = bob.post(f"/api/v2/multiperson/rooms/join/{code}", json={"username": "bob"})
        assert again.status_code == 200
        assert len(again.json()["participants"]) == 2

    def test_join_ended_room(self, client: TestClient) -> None:
        room = _create_room(client)
        client.post(f"/api/v2/multiperson/rooms/{room['id']}/end")
        r = _as("bob").post(
            f"/api/v2/multiperson/rooms/join/{room['join_code']}",
            json={"username": "bob"},
        )
        assert r.status_code == 400


class TestLeave:
    def test_leave_success(self, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
        room = _create_room(client)
        r = client.post(f"/api/v2/multiperson/rooms/{room['id']}/leave")
        assert r.status_code == 200
        assert r.json()["left"] is True
        monkeypatch.setenv(OPERATOR_ENV, "room-operator")
        status = _as("room-operator").get("/api/v2/multiperson/status").json()
        assert status["active_rooms"] == 0

    def test_leave_non_member_refused_as_missing(self, client: TestClient) -> None:
        room = _create_room(client)
        # A caller who never joined must not tell the room exists — folded to the
        # same 404 a missing room gives (no existence oracle), not a 200 no-op.
        r = _as("ghost").post(f"/api/v2/multiperson/rooms/{room['id']}/leave")
        assert r.status_code == 404

    def test_leave_unknown_room(self, client: TestClient) -> None:
        r = client.post("/api/v2/multiperson/rooms/nope/leave")
        assert r.status_code == 404

    def test_leader_leave_promotes_next_participant(self, client: TestClient) -> None:
        room = _create_room(client)
        bob = _as("bob")
        join = bob.post(
            f"/api/v2/multiperson/rooms/join/{room['join_code']}",
            json={"username": "bob", "display_name": "Bob"},
        )
        assert join.status_code == 200
        leave = client.post(f"/api/v2/multiperson/rooms/{room['id']}/leave")
        assert leave.status_code == 200
        # The departed leader is no longer a member and can no longer read the
        # room; read as bob, the promoted leader, to verify the promotion.
        refreshed = bob.get(f"/api/v2/multiperson/rooms/{room['id']}").json()
        assert len(refreshed["participants"]) == 1
        assert refreshed["participants"][0]["display_name"] == "Bob"
        assert refreshed["participants"][0]["role"] == "leader"


class TestSessionLifecycle:
    def test_start_success(self, client: TestClient) -> None:
        room = _create_room(client)
        r = client.post(f"/api/v2/multiperson/rooms/{room['id']}/start")
        assert r.status_code == 200
        assert r.json()["state"] == "running"

    def test_start_non_member_refused_as_missing(self, client: TestClient) -> None:
        # A non-member is refused as a missing room (404), not 403 — a member who
        # is not the leader still gets 403 (see test_multipersoncompat_authz).
        room = _create_room(client)
        r = _as("ghost").post(f"/api/v2/multiperson/rooms/{room['id']}/start")
        assert r.status_code == 404

    def test_start_unknown_room(self, client: TestClient) -> None:
        r = client.post("/api/v2/multiperson/rooms/nope/start")
        assert r.status_code == 404

    def test_start_already_running(self, client: TestClient) -> None:
        room = _create_room(client)
        client.post(f"/api/v2/multiperson/rooms/{room['id']}/start")
        r = client.post(f"/api/v2/multiperson/rooms/{room['id']}/start")
        assert r.status_code == 400

    def test_pause_success(self, client: TestClient) -> None:
        room = _create_room(client)
        client.post(f"/api/v2/multiperson/rooms/{room['id']}/start")
        r = client.post(f"/api/v2/multiperson/rooms/{room['id']}/pause")
        assert r.status_code == 200
        assert r.json()["state"] == "paused"

    def test_pause_non_member_refused_as_missing(self, client: TestClient) -> None:
        room = _create_room(client)
        r = _as("ghost").post(f"/api/v2/multiperson/rooms/{room['id']}/pause")
        assert r.status_code == 404

    def test_pause_unknown_room(self, client: TestClient) -> None:
        r = client.post("/api/v2/multiperson/rooms/nope/pause")
        assert r.status_code == 404

    def test_end_success(self, client: TestClient) -> None:
        room = _create_room(client)
        r = client.post(f"/api/v2/multiperson/rooms/{room['id']}/end")
        assert r.status_code == 200
        assert r.json()["state"] == "ended"

    def test_end_non_member_refused_as_missing(self, client: TestClient) -> None:
        room = _create_room(client)
        r = _as("ghost").post(f"/api/v2/multiperson/rooms/{room['id']}/end")
        assert r.status_code == 404


class TestSyncMode:
    def test_set_sync_mode_success(self, client: TestClient) -> None:
        room = _create_room(client)
        r = client.put(
            f"/api/v2/multiperson/rooms/{room['id']}/sync-mode",
            params={"sync_mode": "democratic"},
        )
        assert r.status_code == 200
        assert r.json()["sync_mode"] == "democratic"

    def test_set_sync_mode_invalid(self, client: TestClient) -> None:
        room = _create_room(client)
        r = client.put(
            f"/api/v2/multiperson/rooms/{room['id']}/sync-mode",
            params={"sync_mode": "telepathic"},
        )
        assert r.status_code == 400

    def test_set_sync_mode_non_member_refused_as_missing(self, client: TestClient) -> None:
        room = _create_room(client)
        r = _as("ghost").put(
            f"/api/v2/multiperson/rooms/{room['id']}/sync-mode",
            params={"sync_mode": "democratic"},
        )
        assert r.status_code == 404

    def test_set_sync_mode_unknown_room(self, client: TestClient) -> None:
        r = client.put(
            "/api/v2/multiperson/rooms/nope/sync-mode",
            params={"sync_mode": "democratic"},
        )
        assert r.status_code == 404


class TestBiometrics:
    def test_update_biometrics_success(self, client: TestClient) -> None:
        room = _create_room(client)
        r = client.post(
            f"/api/v2/multiperson/rooms/{room['id']}/biometrics",
            json={"heart_rate": 60.0, "hrv": 65.0, "coherence": 0.8},
        )
        assert r.status_code == 200

    def test_update_biometrics_non_member_refused_as_missing(self, client: TestClient) -> None:
        room = _create_room(client)
        # A caller who is not a participant cannot submit biometrics, and is
        # refused as a missing room (404) rather than a 400 that confirms it exists.
        r = _as("ghost").post(
            f"/api/v2/multiperson/rooms/{room['id']}/biometrics",
            json={"heart_rate": 60.0},
        )
        assert r.status_code == 404

    def test_update_biometrics_unknown_room(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/multiperson/rooms/nope/biometrics",
            json={},
        )
        assert r.status_code == 404

    def test_update_biometrics_empty_payload(self, client: TestClient) -> None:
        room = _create_room(client)
        r = client.post(
            f"/api/v2/multiperson/rooms/{room['id']}/biometrics",
            json={},
        )
        assert r.status_code == 200


class TestStoreHelpers:
    """The `_MultipersonStore` code-lookup and deletion fallbacks (in-memory backend).

    These exercise the defensive branches the HTTP routes never reach: deleting an
    absent room, a room whose stored `room_code` is not a string, and the
    `get_room_by_code` fallback scan when the join-code index is missing, points at
    a non-string room id, or resolves to a room that has since been deleted.
    """

    @staticmethod
    def _store() -> _MultipersonStore:
        return _MultipersonStore()  # db=None → in-memory fallback backend

    def test_delete_absent_room_returns_false(self) -> None:
        assert self._store().delete_room("no_such_room") is False

    def test_delete_room_with_non_string_code_skips_join_code_index(self) -> None:
        store = self._store()
        store._store("room", "rid1", {"room_id": "rid1", "room_code": None}, user_id="u")
        assert store.delete_room("rid1") is True
        assert store.get_room("rid1") is None

    def test_get_room_by_code_non_string_mapping_falls_through(self) -> None:
        store = self._store()
        store._store("join_code", "ABC123", {"room_id": 12345}, user_id="u")
        assert store.get_room_by_code("abc123") is None

    def test_get_room_by_code_stale_mapping_falls_through(self) -> None:
        store = self._store()
        store._store("join_code", "STALE1", {"room_id": "gone"}, user_id="u")
        # A decoy room with a different code makes the fallback scan iterate a
        # non-matching room (the loop-continue branch) before returning None.
        store._store("room", "decoy", {"room_id": "decoy", "room_code": "OTHER9"}, user_id="u")
        assert store.get_room_by_code("stale1") is None

    def test_get_room_by_code_scan_finds_unindexed_room(self) -> None:
        store = self._store()
        store._store("room", "rid2", {"room_id": "rid2", "room_code": "SCAN01"}, user_id="u")
        found = store.get_room_by_code("scan01")
        assert found is not None
        assert found["room_id"] == "rid2"


class TestRoomInfoAndCoherence:
    def test_get_room_info(self, client: TestClient) -> None:
        room = _create_room(client)
        body = client.get(f"/api/v2/multiperson/rooms/{room['id']}").json()
        assert body["id"] == room["id"]
        assert "group_coherence" in body
        assert "created_at" in body

    def test_get_room_info_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v2/multiperson/rooms/nope")
        assert r.status_code == 404

    def test_coherence_empty(self, client: TestClient) -> None:
        room = _create_room(client)
        body = client.get(f"/api/v2/multiperson/rooms/{room['id']}/coherence").json()
        assert body["collective_coherence"] == 0.0
        assert body["total_participants"] == 1
        assert body["participants_in_coherence"] == 0

    def test_coherence_with_biometrics(self, client: TestClient) -> None:
        room = _create_room(client)
        bob = _as("bob")
        # Add a second participant
        bob.post(
            f"/api/v2/multiperson/rooms/join/{room['join_code']}",
            json={"username": "bob"},
        )
        # Each participant submits their own coherent biometrics via their token.
        for caller in (client, bob):
            caller.post(
                f"/api/v2/multiperson/rooms/{room['id']}/biometrics",
                json={
                    "heart_rate": 65.0,
                    "hrv": 70.0,
                    "breath_rate": 6.0,
                    "coherence": 0.85,
                    "eeg_alpha": 70.0,
                },
            )
        body = client.get(f"/api/v2/multiperson/rooms/{room['id']}/coherence").json()
        assert body["collective_coherence"] == 0.85
        assert body["participants_in_coherence"] == 2
        assert body["total_participants"] == 2

    def test_coherence_unknown_room(self, client: TestClient) -> None:
        r = client.get("/api/v2/multiperson/rooms/nope/coherence")
        assert r.status_code == 404


class TestPersistence:
    def test_room_survives_app_recreation(
        self, client: TestClient, db_url: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        room = _create_room(client)
        leader_id = _leader_id(room)
        client.post(
            f"/api/v2/multiperson/rooms/{room['id']}/biometrics",
            json={"heart_rate": 66.0, "hrv": 61.0, "coherence": 0.84},
        )

        rebooted = _make_client(db_url)
        monkeypatch.setenv(OPERATOR_ENV, "room-operator")
        try:
            status = _as("room-operator").get("/api/v2/multiperson/status").json()
            assert status["active_rooms"] == 1
            restored = rebooted.get(f"/api/v2/multiperson/rooms/{room['id']}").json()
            assert restored["id"] == room["id"]
            assert restored["participants"][0]["id"] == leader_id
            assert restored["participants"][0]["biometrics"]["coherence"] == 0.84
            joined = _as("bob").post(
                f"/api/v2/multiperson/rooms/join/{room['join_code']}",
                json={"username": "bob", "display_name": "Bob"},
            )
            assert joined.status_code == 200
            assert len(joined.json()["participants"]) == 2
        finally:
            rebooted.close()
