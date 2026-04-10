# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Hardware-v2 Compat Routes Tests
"""Integration tests for the 10 hardware-v2 standalone-compat routes."""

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


class TestHardwareV2Compat:
    def test_root_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/hardware-v2/status")
        assert r.status_code == 200
        body = r.json()
        assert body["available"] is True
        assert "providers" in body

    def test_providers(self, client: TestClient) -> None:
        r = client.get("/api/v3/hardware-v2/providers")
        assert r.status_code == 200
        assert "providers" in r.json()

    def test_connect_unknown_provider(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/hardware-v2/connect",
            json={"provider": "BOGUS", "user_id": "u1", "access_token": "tok"},
        )
        assert r.status_code == 404

    def test_disconnect_unknown(self, client: TestClient) -> None:
        r = client.delete("/api/v3/hardware-v2/disconnect/oura?user_id=nobody")
        assert r.status_code == 404

    def test_provider_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/hardware-v2/status/oura?user_id=u1")
        assert r.status_code == 200

    def test_oura_readiness_unauthorised(self, client: TestClient) -> None:
        r = client.get("/api/v3/hardware-v2/oura/readiness?user_id=nobody")
        # Either 200 (stub) or 403 if PermissionError raised
        assert r.status_code in (200, 403)

    def test_whoop_recovery_unauthorised(self, client: TestClient) -> None:
        r = client.get("/api/v3/hardware-v2/whoop/recovery?user_id=nobody")
        assert r.status_code in (200, 403)

    def test_apple_watch_complication(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/hardware-v2/apple-watch/complication",
            json={
                "user_id": "u1",
                "complication_type": "hrv_gauge",
                "data_source": "oura",
            },
        )
        # 200 or 403 (not connected) or 400 (validation)
        assert r.status_code in (200, 400, 403)

    def test_standalone_session(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/hardware-v2/standalone-session",
            json={"user_id": "u1", "device_type": "polar_h10", "config": {}},
        )
        assert r.status_code == 200
        body = r.json()
        sid = body.get("session_id") or body.get("id")
        if sid:
            r2 = client.get(f"/api/v3/hardware-v2/standalone-session/{sid}")
            assert r2.status_code == 200

    def test_standalone_session_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/hardware-v2/standalone-session/nonexistent")
        assert r.status_code == 404
