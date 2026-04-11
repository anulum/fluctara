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
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


class TestWebXRCompat:
    def test_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/webxr/status")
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

    def test_session_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/webxr/session/nonexistent")
        assert r.status_code == 404

    def test_room_lifecycle(self, client: TestClient) -> None:
        # create
        r = client.post(
            "/api/v3/webxr/room/create",
            json={"user_id": "host", "name": "Main", "max_participants": 4},
        )
        assert r.status_code == 200
        room_id = r.json()["room_id"]
        # join
        r2 = client.post(
            "/api/v3/webxr/room/join",
            json={"user_id": "guest", "room_id": room_id},
        )
        assert r2.status_code == 200
        assert "guest" in r2.json()["participants"]
        # get
        r3 = client.get(f"/api/v3/webxr/room/{room_id}")
        assert r3.status_code == 200
        # leave
        r4 = client.post(
            "/api/v3/webxr/room/leave",
            json={"user_id": "guest", "room_id": room_id},
        )
        assert r4.status_code == 200
        assert "guest" not in r4.json()["participants"]

    def test_room_join_unknown(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/webxr/room/join",
            json={"user_id": "u1", "room_id": "nonexistent"},
        )
        assert r.status_code == 404
