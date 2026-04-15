# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multi-person Session Compat Routes Tests
"""Integration tests for the 11 /api/v2/multiperson/* compat routes."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.db.engine import get_session, init_db
from fluctara.db.models import GenericStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _make_client(db_url: str) -> TestClient:
    init_db(db_url)
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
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
    def test_status_empty(self, client: TestClient) -> None:
        body = client.get("/api/v2/multiperson/status").json()
        assert body["status"] == "ok"
        assert body["available"] is True
        assert body["active_rooms"] == 0

    def test_status_with_rooms(self, client: TestClient) -> None:
        _create_room(client)
        body = client.get("/api/v2/multiperson/status").json()
        assert body["active_rooms"] == 1

    def test_status_ignores_ended_rooms(self, client: TestClient) -> None:
        room = _create_room(client)
        leader_id = _leader_id(room)
        client.post(
            f"/api/v2/multiperson/rooms/{room['id']}/end",
            params={"user_id": leader_id},
        )
        body = client.get("/api/v2/multiperson/status").json()
        assert body["active_rooms"] == 0


class TestCreateRoom:
    def test_create_default(self, client: TestClient) -> None:
        body = _create_room(client)
        assert body["status"] == "ok"
        assert body["state"] == "waiting"
        assert body["sync_mode"] == "adaptive"
        assert body["max_participants"] == 5
        assert len(body["join_code"]) == 6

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
        r = client.post(
            f"/api/v2/multiperson/rooms/join/{code}",
            json={"username": "bob", "display_name": "Bob"},
        )
        assert r.status_code == 200
        body = r.json()
        assert len(body["participants"]) == 2

    def test_join_lowercase_code(self, client: TestClient) -> None:
        room = _create_room(client)
        code = str(room["join_code"]).lower()
        r = client.post(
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
        client.post(
            f"/api/v2/multiperson/rooms/join/{code}",
            json={"username": "bob"},
        )
        r = client.post(
            f"/api/v2/multiperson/rooms/join/{code}",
            json={"username": "carol"},
        )
        assert r.status_code == 404

    def test_join_ended_room(self, client: TestClient) -> None:
        room = _create_room(client)
        leader_id = _leader_id(room)
        client.post(
            f"/api/v2/multiperson/rooms/{room['id']}/end",
            params={"user_id": leader_id},
        )
        r = client.post(
            f"/api/v2/multiperson/rooms/join/{room['join_code']}",
            json={"username": "bob"},
        )
        assert r.status_code == 400


class TestLeave:
    def test_leave_success(self, client: TestClient) -> None:
        room = _create_room(client)
        leader_id = _leader_id(room)
        r = client.post(
            f"/api/v2/multiperson/rooms/{room['id']}/leave",
            params={"user_id": leader_id},
        )
        assert r.status_code == 200
        assert r.json()["left"] is True
        status = client.get("/api/v2/multiperson/status").json()
        assert status["active_rooms"] == 0

    def test_leave_unknown_user(self, client: TestClient) -> None:
        room = _create_room(client)
        r = client.post(
            f"/api/v2/multiperson/rooms/{room['id']}/leave",
            params={"user_id": "ghost"},
        )
        assert r.status_code == 200
        assert r.json()["left"] is False

    def test_leave_unknown_room(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/multiperson/rooms/nope/leave",
            params={"user_id": "x"},
        )
        assert r.status_code == 404

    def test_leader_leave_promotes_next_participant(self, client: TestClient) -> None:
        room = _create_room(client)
        join = client.post(
            f"/api/v2/multiperson/rooms/join/{room['join_code']}",
            json={"username": "bob", "display_name": "Bob"},
        )
        assert join.status_code == 200
        leader_id = _leader_id(room)
        leave = client.post(
            f"/api/v2/multiperson/rooms/{room['id']}/leave",
            params={"user_id": leader_id},
        )
        assert leave.status_code == 200
        refreshed = client.get(f"/api/v2/multiperson/rooms/{room['id']}").json()
        assert len(refreshed["participants"]) == 1
        assert refreshed["participants"][0]["display_name"] == "Bob"
        assert refreshed["participants"][0]["role"] == "leader"


class TestSessionLifecycle:
    def test_start_success(self, client: TestClient) -> None:
        room = _create_room(client)
        leader_id = _leader_id(room)
        r = client.post(
            f"/api/v2/multiperson/rooms/{room['id']}/start",
            params={"user_id": leader_id},
        )
        assert r.status_code == 200
        assert r.json()["state"] == "running"

    def test_start_not_leader(self, client: TestClient) -> None:
        room = _create_room(client)
        r = client.post(
            f"/api/v2/multiperson/rooms/{room['id']}/start",
            params={"user_id": "ghost"},
        )
        assert r.status_code == 403

    def test_start_unknown_room(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/multiperson/rooms/nope/start",
            params={"user_id": "x"},
        )
        assert r.status_code == 404

    def test_start_already_running(self, client: TestClient) -> None:
        room = _create_room(client)
        leader_id = _leader_id(room)
        client.post(
            f"/api/v2/multiperson/rooms/{room['id']}/start",
            params={"user_id": leader_id},
        )
        r = client.post(
            f"/api/v2/multiperson/rooms/{room['id']}/start",
            params={"user_id": leader_id},
        )
        assert r.status_code == 400

    def test_pause_success(self, client: TestClient) -> None:
        room = _create_room(client)
        leader_id = _leader_id(room)
        client.post(
            f"/api/v2/multiperson/rooms/{room['id']}/start",
            params={"user_id": leader_id},
        )
        r = client.post(
            f"/api/v2/multiperson/rooms/{room['id']}/pause",
            params={"user_id": leader_id},
        )
        assert r.status_code == 200
        assert r.json()["state"] == "paused"

    def test_pause_not_leader(self, client: TestClient) -> None:
        room = _create_room(client)
        r = client.post(
            f"/api/v2/multiperson/rooms/{room['id']}/pause",
            params={"user_id": "ghost"},
        )
        assert r.status_code == 403

    def test_pause_unknown_room(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/multiperson/rooms/nope/pause",
            params={"user_id": "x"},
        )
        assert r.status_code == 404

    def test_end_success(self, client: TestClient) -> None:
        room = _create_room(client)
        leader_id = _leader_id(room)
        r = client.post(
            f"/api/v2/multiperson/rooms/{room['id']}/end",
            params={"user_id": leader_id},
        )
        assert r.status_code == 200
        assert r.json()["state"] == "ended"

    def test_end_not_leader(self, client: TestClient) -> None:
        room = _create_room(client)
        r = client.post(
            f"/api/v2/multiperson/rooms/{room['id']}/end",
            params={"user_id": "ghost"},
        )
        assert r.status_code == 403


class TestSyncMode:
    def test_set_sync_mode_success(self, client: TestClient) -> None:
        room = _create_room(client)
        leader_id = _leader_id(room)
        r = client.put(
            f"/api/v2/multiperson/rooms/{room['id']}/sync-mode",
            params={"sync_mode": "democratic", "user_id": leader_id},
        )
        assert r.status_code == 200
        assert r.json()["sync_mode"] == "democratic"

    def test_set_sync_mode_invalid(self, client: TestClient) -> None:
        room = _create_room(client)
        leader_id = _leader_id(room)
        r = client.put(
            f"/api/v2/multiperson/rooms/{room['id']}/sync-mode",
            params={"sync_mode": "telepathic", "user_id": leader_id},
        )
        assert r.status_code == 400

    def test_set_sync_mode_not_leader(self, client: TestClient) -> None:
        room = _create_room(client)
        r = client.put(
            f"/api/v2/multiperson/rooms/{room['id']}/sync-mode",
            params={"sync_mode": "democratic", "user_id": "ghost"},
        )
        assert r.status_code == 403

    def test_set_sync_mode_unknown_room(self, client: TestClient) -> None:
        r = client.put(
            "/api/v2/multiperson/rooms/nope/sync-mode",
            params={"sync_mode": "democratic", "user_id": "x"},
        )
        assert r.status_code == 404


class TestBiometrics:
    def test_update_biometrics_success(self, client: TestClient) -> None:
        room = _create_room(client)
        leader_id = _leader_id(room)
        r = client.post(
            f"/api/v2/multiperson/rooms/{room['id']}/biometrics",
            params={"user_id": leader_id},
            json={"heart_rate": 60.0, "hrv": 65.0, "coherence": 0.8},
        )
        assert r.status_code == 200

    def test_update_biometrics_unknown_user(self, client: TestClient) -> None:
        room = _create_room(client)
        r = client.post(
            f"/api/v2/multiperson/rooms/{room['id']}/biometrics",
            params={"user_id": "ghost"},
            json={"heart_rate": 60.0},
        )
        assert r.status_code == 400

    def test_update_biometrics_unknown_room(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/multiperson/rooms/nope/biometrics",
            params={"user_id": "x"},
            json={},
        )
        assert r.status_code == 404

    def test_update_biometrics_empty_payload(self, client: TestClient) -> None:
        room = _create_room(client)
        leader_id = _leader_id(room)
        r = client.post(
            f"/api/v2/multiperson/rooms/{room['id']}/biometrics",
            params={"user_id": leader_id},
            json={},
        )
        assert r.status_code == 200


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
        leader_id = _leader_id(room)
        # Add a second participant
        join = client.post(
            f"/api/v2/multiperson/rooms/join/{room['join_code']}",
            json={"username": "bob"},
        ).json()
        bob_id = join["participants"][-1]["id"]
        # Submit coherent biometrics
        for uid in (leader_id, bob_id):
            client.post(
                f"/api/v2/multiperson/rooms/{room['id']}/biometrics",
                params={"user_id": uid},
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
    def test_room_survives_app_recreation(self, client: TestClient, db_url: str) -> None:
        room = _create_room(client)
        leader_id = _leader_id(room)
        client.post(
            f"/api/v2/multiperson/rooms/{room['id']}/biometrics",
            params={"user_id": leader_id},
            json={"heart_rate": 66.0, "hrv": 61.0, "coherence": 0.84},
        )

        rebooted = _make_client(db_url)
        try:
            status = rebooted.get("/api/v2/multiperson/status").json()
            assert status["active_rooms"] == 1
            restored = rebooted.get(f"/api/v2/multiperson/rooms/{room['id']}").json()
            assert restored["id"] == room["id"]
            assert restored["participants"][0]["id"] == leader_id
            assert restored["participants"][0]["biometrics"]["coherence"] == 0.84
            joined = rebooted.post(
                f"/api/v2/multiperson/rooms/join/{room['join_code']}",
                json={"username": "bob", "display_name": "Bob"},
            )
            assert joined.status_code == 200
            assert len(joined.json()["participants"]) == 2
        finally:
            rebooted.close()
