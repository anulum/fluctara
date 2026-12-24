# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — XR Compat Routes Tests
"""Integration tests for the 11 xr standalone-compat routes (Batch B)."""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.xrcompat import erase_user_data
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.server import _AUTH_SECRET


@pytest.fixture(autouse=True)
def _cleanup_xr() -> Iterator[None]:
    """Release the sessions and rooms hosted by this suite's authenticated caller."""
    yield
    erase_user_data("test_user")


def _headers(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(user_id, _AUTH_SECRET)}"}


class TestXRCompat:
    def test_status_is_operator_only(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Session and room counts span the platform, so only an operator reads them."""
        assert client.get("/api/v3/xr/status").status_code == 403
        monkeypatch.setenv(OPERATOR_ENV, "xr-operator")
        r = client.get("/api/v3/xr/status", headers=_headers("xr-operator"))
        assert r.status_code == 200
        body = r.json()
        assert body["available"] is True
        assert body["environment_count"] >= 5

    def test_environments(self, client: TestClient) -> None:
        r = client.get("/api/v3/xr/environments")
        assert r.status_code == 200
        envs = r.json()["environments"]
        assert any(e["env_id"] == "cosmic_drift" for e in envs)

    def test_environment_lookup(self, client: TestClient) -> None:
        r = client.get("/api/v3/xr/environments/forest_glade")
        assert r.status_code == 200
        assert r.json()["theme"] == "nature"

    def test_environment_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/xr/environments/BOGUS")
        assert r.status_code == 404

    def test_session_lifecycle(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        r = client.post(
            "/api/v3/xr/session/start",
            json={"user_id": "u1", "environment": "ocean_horizon", "duration_minutes": 15},
        )
        assert r.status_code == 200
        sid = r.json()["session_id"]

        # spatial audio
        r2 = client.post(
            f"/api/v3/xr/session/{sid}/spatial-audio",
            json={"azimuth": 45.0, "elevation": 10.0, "distance": 2.0},
        )
        assert r2.status_code == 200
        assert r2.json()["spatial_position"]["azimuth"] == 45.0

        # audio source
        r3 = client.post(
            f"/api/v3/xr/session/{sid}/audio-source",
            json={"source_type": "ambient", "frequency_hz": 220.0, "amplitude": 0.5},
        )
        assert r3.status_code == 200
        assert "source_id" in r3.json()

        # The body at startup named u1, but only the token owner controls the session.
        assert r.json()["user_id"] == "test_user"
        path = "/api/v3/xr/eye-tracking/record"
        analysis = f"/api/v3/xr/eye-tracking/{sid}/analysis"
        payload = {
            "session_id": sid,
            "fixations": [
                {"x": 0.5, "y": 0.5, "duration_ms": 250},
                {"x": 0.6, "y": 0.4, "duration_ms": 180},
            ],
        }
        grant_biometrics("u1")
        foreign = client.post(path, json=payload, headers=_headers("u1"))
        assert foreign.status_code == 404
        denied = client.post(path, json=payload)
        assert denied.status_code == 403
        assert denied.json()["detail"]["reason"] == "missing_grant"
        assert client.get(analysis).json()["fixation_count"] == 0
        grant_biometrics("test_user")
        r4 = client.post(path, json=payload)
        assert r4.status_code == 200
        assert r4.json()["recorded"] == 2

        r5 = client.get(f"/api/v3/xr/eye-tracking/{sid}/analysis")
        assert r5.status_code == 200
        assert r5.json()["fixation_count"] == 2

        assert r5.json()["average_duration_ms"] == 215.0
        assert client.get(analysis, headers=_headers("u1")).status_code == 404

        # end
        r6 = client.post(f"/api/v3/xr/session/{sid}/end")
        assert r6.status_code == 200
        assert r6.json()["ended_at"] is not None

    def test_session_start_invalid_env(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/xr/session/start",
            json={"user_id": "u1", "environment": "BOGUS", "duration_minutes": 10},
        )
        assert r.status_code == 400

    def test_session_unknown_end(self, client: TestClient) -> None:
        r = client.post("/api/v3/xr/session/nonexistent/end")
        assert r.status_code == 404

    def test_social_room(self, client: TestClient) -> None:
        # create — the host is the token user.
        r = client.post(
            "/api/v3/xr/social/room/create",
            json={"name": "Test Room", "max_participants": 4},
        )
        assert r.status_code == 200
        assert r.json()["host_user_id"] == "test_user"
        room_id = r.json()["room_id"]
        # join as a distinct authenticated caller
        r2 = client.post(f"/api/v3/xr/social/room/{room_id}/join", headers=_headers("guest1"))
        assert r2.status_code == 200
        assert "guest1" in r2.json()["participants"]

    def test_social_room_join_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v3/xr/social/room/nonexistent/join")
        assert r.status_code == 404


class TestXRSessionErrorPaths:
    def test_spatial_audio_unknown_session(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/xr/session/nonexistent/spatial-audio",
            json={"azimuth": 0.0, "elevation": 0.0, "distance": 1.0},
        )
        assert r.status_code == 404

    def test_audio_source_unknown_session(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/xr/session/nonexistent/audio-source",
            json={"source_type": "ambient", "frequency_hz": 220.0, "amplitude": 0.5},
        )
        assert r.status_code == 404

    def test_eye_tracking_record_unknown_session(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("test_user")
        r = client.post(
            "/api/v3/xr/eye-tracking/record",
            json={"session_id": "nonexistent", "fixations": []},
        )
        assert r.status_code == 404

    def test_eye_tracking_analysis_empty(self, client: TestClient) -> None:
        # A freshly started session with no recorded fixations returns the
        # empty-analysis branch. Analysis now requires an owned session, so a
        # made-up session id is an indistinguishable 404 (see the authz suite);
        # the empty branch is exercised against a real session the caller owns.
        sid = client.post("/api/v3/xr/session/start", json={"environment": "cosmic_drift"}).json()[
            "session_id"
        ]
        r = client.get(f"/api/v3/xr/eye-tracking/{sid}/analysis")
        assert r.status_code == 200
        body = r.json()
        assert body["fixation_count"] == 0
        assert body["average_duration_ms"] == 0.0


class TestXRSocialRoomEdgeCases:
    def test_room_full(self, client: TestClient) -> None:
        # Create with max_participants=1; the host (token user) already counts.
        r = client.post(
            "/api/v3/xr/social/room/create",
            json={"name": "Tiny", "max_participants": 1},
        )
        room_id = r.json()["room_id"]
        r2 = client.post(f"/api/v3/xr/social/room/{room_id}/join", headers=_headers("guest"))
        assert r2.status_code == 409

    def test_room_join_idempotent(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/xr/social/room/create",
            json={"name": "Idem", "max_participants": 4},
        )
        room_id = r.json()["room_id"]
        # The host (token user) is already in participants — the no-op branch.
        r2 = client.post(f"/api/v3/xr/social/room/{room_id}/join")
        assert r2.status_code == 200
        assert r2.json()["participants"].count("test_user") == 1
