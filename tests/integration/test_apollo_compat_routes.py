# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Apollo Compat Routes Tests
"""Integration tests for the 9 apollo standalone-compat routes (Batch B)."""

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


class TestApolloCompat:
    def test_scan(self, client: TestClient) -> None:
        r = client.post("/api/v1/apollo/scan")
        assert r.status_code == 200
        assert r.json()["count"] >= 1

    def test_vibes(self, client: TestClient) -> None:
        r = client.get("/api/v1/apollo/vibes")
        assert r.status_code == 200
        body = r.json()
        ids = {v["id"] for v in body["vibes"]}
        assert {"energy", "social", "sleep_renew"}.issubset(ids)

    def test_full_lifecycle(self, client: TestClient) -> None:
        c = client.post("/api/v1/apollo/connect", json={"user_id": "u1"})
        assert c.status_code == 200
        # start vibe
        s = client.post(
            "/api/v1/apollo/vibe/start",
            json={
                "user_id": "u1",
                "vibe": "energy",
                "intensity": 0.6,
                "duration_minutes": 10,
            },
        )
        assert s.status_code == 200
        # The session owner is the bearer-token user, not the spoofed body value.
        assert s.json()["user_id"] == "test_user"
        session_id = s.json()["session_id"]
        # session lookup
        g = client.get(f"/api/v1/apollo/session/{session_id}")
        assert g.status_code == 200
        # adjust intensity
        i = client.post(
            "/api/v1/apollo/intensity",
            json={"session_id": session_id, "intensity": 0.4},
        )
        assert i.status_code == 200
        # stop vibe
        st = client.post("/api/v1/apollo/vibe/stop", json={"session_id": session_id})
        assert st.status_code == 200
        assert st.json()["status"] == "stopped"
        # disconnect
        d = client.post("/api/v1/apollo/disconnect")
        assert d.status_code == 200

    def test_recommend(self, client: TestClient) -> None:
        r = client.get("/api/v1/apollo/recommend?state=stressed&time_of_day=evening")
        assert r.status_code == 200
        body = r.json()
        assert body["recommended_vibe"] == "relax_unwind"

    def test_vibe_start_invalid(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/apollo/vibe/start",
            json={"user_id": "u1", "vibe": "BOGUS", "intensity": 0.5, "duration_minutes": 10},
        )
        assert r.status_code == 400

    def test_session_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v1/apollo/session/nonexistent")
        assert r.status_code == 404


class TestApolloEdgeCases:
    def test_disconnect_by_id(self, client: TestClient) -> None:
        c = client.post("/api/v1/apollo/connect", json={"user_id": "u1"})
        device_id = c.json()["device_id"]
        r = client.post(f"/api/v1/apollo/disconnect?device_id={device_id}")
        assert r.status_code == 200
        assert r.json()["device_id"] == device_id

    def test_vibe_stop_unknown(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/apollo/vibe/stop",
            json={"session_id": "nonexistent"},
        )
        assert r.status_code == 404

    def test_intensity_unknown(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/apollo/intensity",
            json={"session_id": "nonexistent", "intensity": 0.5},
        )
        assert r.status_code == 404

    def test_recommend_default_unknown_state(self, client: TestClient) -> None:
        r = client.get("/api/v1/apollo/recommend?state=unknown_state&time_of_day=morning")
        assert r.status_code == 200
        assert r.json()["recommended_vibe"] == "clear_focused"

    def test_disconnect_unknown_device_id(self, client: TestClient) -> None:
        # device_id provided but no such device → 404 path
        r = client.post("/api/v1/apollo/disconnect?device_id=apl_doesnotexist")
        assert r.status_code == 404
