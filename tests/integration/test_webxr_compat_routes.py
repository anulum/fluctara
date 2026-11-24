# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WebXR Compat Routes Tests
"""Integration tests for the 16 webxr standalone-compat HTTP routes (Batch B)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(autouse=True)
def _biometric_choice_given(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests exercise the XR routes; the biometric choice has its own tests."""
    for module in ("xrcompat", "webxrcompat"):
        monkeypatch.setattr(
            f"fluctara.api.v1.{module}.require_biometric_choice", lambda user_id: None
        )


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


def _as(user_id: str) -> TestClient:
    # A second authenticated caller; webxr room state is module-global so a fresh
    # app instance still joins/leaves the same rooms.
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


class TestWebXRCompat:
    def test_status_is_operator_only(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Session and room counts span the platform, so only an operator reads them."""
        assert client.get("/api/v3/webxr/status").status_code == 403
        monkeypatch.setenv(OPERATOR_ENV, "xr-operator")
        r = _as("xr-operator").get("/api/v3/webxr/status")
        assert r.status_code == 200
        body = r.json()
        assert body["available"] is True
        assert body["environments"] >= 5

    def test_environments(self, client: TestClient) -> None:
        r = client.get("/api/v3/webxr/environments")
        assert r.status_code == 200
        envs = r.json()["environments"]
        assert any(e["env_id"] == "calm_room" for e in envs)

    def test_session_full_lifecycle(self, client: TestClient) -> None:
        # create
        r = client.post(
            "/api/v3/webxr/session/create",
            json={"user_id": "u1", "environment": "calm_room", "mode": "immersive_vr"},
        )
        assert r.status_code == 200
        sid = r.json()["session_id"]
        # start
        r2 = client.post(f"/api/v3/webxr/session/{sid}/start")
        assert r2.status_code == 200
        assert r2.json()["started_at"] is not None
        # pose
        r3 = client.post(
            f"/api/v3/webxr/session/{sid}/pose",
            json={"position": [0.0, 1.6, 0.0], "orientation": [0.0, 0.0, 0.0, 1.0]},
        )
        assert r3.status_code == 200
        assert r3.json()["recorded"] is True
        # hand
        r4 = client.post(
            f"/api/v3/webxr/session/{sid}/hand",
            json={"hand": "left", "joints": [[0.0, 0.0, 0.0]]},
        )
        assert r4.status_code == 200
        assert r4.json()["hand"] == "left"
        # eye
        r5 = client.post(
            f"/api/v3/webxr/session/{sid}/eye",
            json={"gaze_origin": [0.0, 1.6, 0.0], "gaze_direction": [0.0, 0.0, -1.0]},
        )
        assert r5.status_code == 200
        # biometrics
        r6 = client.post(
            f"/api/v3/webxr/session/{sid}/biometrics",
            json={"hrv_rmssd": 45.0, "heart_rate": 65.0, "coherence": 0.7},
        )
        assert r6.status_code == 200
        # JSON booleans are refused across numeric sample fields.
        for path, bad_body in (
            (
                f"/api/v3/webxr/session/{sid}/pose",
                {"position": [True, 0.0, 0.0], "orientation": [0.0, 0.0, 0.0, 1.0]},
            ),
            (
                f"/api/v3/webxr/session/{sid}/hand",
                {"hand": "left", "joints": [[False, 0.0, 0.0]]},
            ),
            (
                f"/api/v3/webxr/session/{sid}/eye",
                {"gaze_origin": [0.0, 0.0, 0.0], "gaze_direction": [0.0, True, -1.0]},
            ),
            (f"/api/v3/webxr/session/{sid}/biometrics", {"heart_rate": True}),
        ):
            assert client.post(path, json=bad_body).status_code == 422
        # visualization
        r7 = client.get(f"/api/v3/webxr/session/{sid}/visualization")
        assert r7.status_code == 200
        body = r7.json()
        assert body["pose_samples"] == 1
        assert body["hand_samples"] == 1
        # session lookup
        r8 = client.get(f"/api/v3/webxr/session/{sid}")
        assert r8.status_code == 200
        # stop
        r9 = client.post(f"/api/v3/webxr/session/{sid}/stop")
        assert r9.status_code == 200
        # delete
        r10 = client.delete(f"/api/v3/webxr/session/{sid}")
        assert r10.status_code == 200

    def test_session_create_invalid_env(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/webxr/session/create",
            json={"user_id": "u1", "environment": "BOGUS", "mode": "immersive_vr"},
        )
        assert r.status_code == 400
        assert r.json() == {"detail": "Unknown environment"}

    def test_session_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/webxr/session/nonexistent")
        assert r.status_code == 404

    def test_room_lifecycle(self, client: TestClient) -> None:
        guest = _as("guest")
        # create — the host is the token user.
        r = client.post(
            "/api/v3/webxr/room/create",
            json={"name": "Main", "max_participants": 4},
        )
        assert r.status_code == 200
        assert r.json()["host_user_id"] == "test_user"
        room_id = r.json()["room_id"]
        # join as a distinct authenticated caller
        r2 = guest.post("/api/v3/webxr/room/join", json={"room_id": room_id})
        assert r2.status_code == 200
        assert "guest" in r2.json()["participants"]
        # get
        r3 = client.get(f"/api/v3/webxr/room/{room_id}")
        assert r3.status_code == 200
        # leave
        r4 = guest.post("/api/v3/webxr/room/leave", json={"room_id": room_id})
        assert r4.status_code == 200
        assert "guest" not in r4.json()["participants"]

    def test_room_join_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v3/webxr/room/join", json={"room_id": "nonexistent"})
        assert r.status_code == 404


class TestWebXRSessionErrorPaths:
    """Cover all 'session not found' branches across the sample/visualization routes."""

    def test_start_unknown_session(self, client: TestClient) -> None:
        r = client.post("/api/v3/webxr/session/nonexistent/start")
        assert r.status_code == 404

    def test_stop_unknown_session(self, client: TestClient) -> None:
        r = client.post("/api/v3/webxr/session/nonexistent/stop")
        assert r.status_code == 404

    def test_delete_unknown_session(self, client: TestClient) -> None:
        r = client.delete("/api/v3/webxr/session/nonexistent")
        assert r.status_code == 404

    def test_pose_unknown_session(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/webxr/session/nonexistent/pose",
            json={"position": [0, 0, 0], "orientation": [0, 0, 0, 1]},
        )
        assert r.status_code == 404

    def test_hand_unknown_session(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/webxr/session/nonexistent/hand",
            json={"hand": "left", "joints": []},
        )
        assert r.status_code == 404

    def test_eye_unknown_session(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/webxr/session/nonexistent/eye",
            json={"gaze_origin": [0, 0, 0], "gaze_direction": [0, 0, -1]},
        )
        assert r.status_code == 404

    def test_biometrics_unknown_session(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/webxr/session/nonexistent/biometrics",
            json={"hrv_rmssd": 50.0},
        )
        assert r.status_code == 404

    def test_visualization_unknown_session(self, client: TestClient) -> None:
        r = client.get("/api/v3/webxr/session/nonexistent/visualization")
        assert r.status_code == 404

    def test_session_stop_without_start_no_duration(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/webxr/session/create",
            json={"user_id": "u1", "environment": "calm_room", "mode": "immersive_vr"},
        )
        sid = r.json()["session_id"]
        # Stop without start — covers the "started_at is None" branch
        r2 = client.post(f"/api/v3/webxr/session/{sid}/stop")
        assert r2.status_code == 200
        assert r2.json()["stopped_at"] is not None


class TestWebXRRoomEdgeCases:
    def test_room_join_idempotent(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/webxr/room/create",
            json={"name": "Test", "max_participants": 4},
        )
        room_id = r.json()["room_id"]
        # The host (token user) is already in participants — "already in room" branch.
        r2 = client.post("/api/v3/webxr/room/join", json={"room_id": room_id})
        assert r2.status_code == 200
        assert r2.json()["participants"].count("test_user") == 1

    def test_room_join_room_full(self, client: TestClient) -> None:
        assert (
            client.post(
                "/api/v3/webxr/room/create",
                json={"name": "BoolRoom", "max_participants": True},
            ).status_code
            == 422
        )
        r = client.post(
            "/api/v3/webxr/room/create",
            json={"name": "Tiny", "max_participants": 1},
        )
        room_id = r.json()["room_id"]
        # Re-joining as an existing member (host) of a full room must stay idempotent 200.
        rejoin = client.post("/api/v3/webxr/room/join", json={"room_id": room_id})
        assert rejoin.status_code == 200
        assert rejoin.json()["participants"] == ["test_user"]
        r2 = _as("guest").post("/api/v3/webxr/room/join", json={"room_id": room_id})
        assert r2.status_code == 409

    def test_room_leave_unknown_room(self, client: TestClient) -> None:
        r = client.post("/api/v3/webxr/room/leave", json={"room_id": "nonexistent"})
        assert r.status_code == 404

    def test_room_leave_user_not_in_room(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/webxr/room/create",
            json={"name": "Test", "max_participants": 4},
        )
        room_id = r.json()["room_id"]
        # A stranger who never joined — covers the no-op branch.
        r2 = _as("stranger").post("/api/v3/webxr/room/leave", json={"room_id": room_id})
        assert r2.status_code == 200

    def test_room_get_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/webxr/room/nonexistent")
        assert r.status_code == 404
