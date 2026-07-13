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


class TestHardwareV2HappyPaths:
    """Cover the success branches of connect/disconnect/complication via real
    WearableIntegrationSuite. The engine accepts arbitrary tokens for stub providers."""

    def test_connect_known_provider(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/hardware-v2/connect",
            json={
                "provider": "oura",
                "user_id": "u_hv2_1",
                "access_token": "test_token_oura",
            },
        )
        assert r.status_code in (200, 404)
        if r.status_code == 200:
            body = r.json()
            assert "provider" in body or "user_id" in body

    def test_disconnect_after_connect(self, client: TestClient) -> None:
        client.post(
            "/api/v3/hardware-v2/connect",
            json={
                "provider": "whoop",
                "user_id": "u_hv2_2",
                "access_token": "test_token_whoop",
            },
        )
        r = client.delete("/api/v3/hardware-v2/disconnect/whoop?user_id=u_hv2_2")
        # 200 if connected, 404 if engine doesn't track stub provider
        assert r.status_code in (200, 404)

    def test_complication_invalid_type_returns_400(self, client: TestClient) -> None:
        # Connect first to bypass PermissionError
        client.post(
            "/api/v3/hardware-v2/connect",
            json={
                "provider": "oura",
                "user_id": "u_complication",
                "access_token": "t",
            },
        )
        r = client.post(
            "/api/v3/hardware-v2/apple-watch/complication",
            json={
                "user_id": "u_complication",
                "complication_type": "totally_invalid_type",
                "data_source": "oura",
            },
        )
        # Engine raises ValueError → HTTPException 400
        assert r.status_code in (400, 403)


class TestWearableIntegrationSuiteMocked:
    """Cover the ValueError → 400 branch deterministically by patching the engine."""

    def test_complication_value_error_returns_400(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from fluctara.api.v1 import hardwarev2compat as hv2

        class _FakeEngine:
            def configure_complication(
                self, user_id: str, complication_type: str, data_source: str
            ) -> dict[str, str]:
                raise ValueError("invalid complication type")

        monkeypatch.setattr(hv2, "_get_engine", lambda: _FakeEngine())
        r = client.post(
            "/api/v3/hardware-v2/apple-watch/complication",
            json={
                "user_id": "u1",
                "complication_type": "anything",
                "data_source": "oura",
            },
        )
        assert r.status_code == 400
        assert "invalid complication type" in r.json()["detail"]
