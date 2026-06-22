# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — FocusCalm Compat Routes Tests
"""Integration tests for the 8 focuscalm standalone-compat routes (Batch B)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.focuscalmcompat as focuscalm_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    focuscalm_module._devices.clear()
    focuscalm_module._sessions.clear()
    focuscalm_module._calibrations.clear()


class TestFocusCalmCompat:
    def test_scan(self, client: TestClient) -> None:
        r = client.post("/api/v1/focuscalm/scan")
        assert r.status_code == 200
        body = r.json()
        assert body["available"] is True
        assert len(body["devices"]) >= 1

    def test_full_lifecycle(self, client: TestClient) -> None:
        # connect
        r = client.post("/api/v1/focuscalm/connect", json={"user_id": "u1"})
        assert r.status_code == 200
        device_id = r.json()["device_id"]
        # device lookup
        r2 = client.get(f"/api/v1/focuscalm/device/{device_id}")
        assert r2.status_code == 200
        assert r2.json()["device_id"] == device_id
        # The device owner is the bearer-token user, not the spoofed body user_id.
        assert r2.json()["user_id"] == "test_user"
        # calibrate
        r3 = client.post(
            f"/api/v1/focuscalm/calibrate?device_id={device_id}",
            json={"user_id": "u1", "duration_seconds": 30},
        )
        assert r3.status_code == 200
        assert r3.json()["device_id"] == device_id
        # session start
        r4 = client.post(
            "/api/v1/focuscalm/session/start",
            json={"user_id": "u1", "device_id": device_id, "session_type": "focus"},
        )
        assert r4.status_code == 200
        session_id = r4.json()["session_id"]
        # metrics during session
        r5 = client.get(f"/api/v1/focuscalm/metrics?session_id={session_id}")
        assert r5.status_code == 200
        body = r5.json()
        assert "focus_score" in body and "calm_score" in body
        # session stop
        r6 = client.post(
            "/api/v1/focuscalm/session/stop",
            json={"session_id": session_id},
        )
        assert r6.status_code == 200
        assert r6.json()["stopped_at"] is not None
        # disconnect
        r7 = client.post(f"/api/v1/focuscalm/disconnect?device_id={device_id}")
        assert r7.status_code == 200
        assert r7.json()["disconnected"] is True

    def test_metrics_unknown_session(self, client: TestClient) -> None:
        r = client.get("/api/v1/focuscalm/metrics?session_id=nonexistent")
        assert r.status_code == 404

    def test_session_start_unknown_device(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/focuscalm/session/start",
            json={"user_id": "u1", "device_id": "nonexistent", "session_type": "focus"},
        )
        assert r.status_code == 404

    def test_disconnect_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v1/focuscalm/disconnect?device_id=nonexistent")
        assert r.status_code == 404


class TestFocusCalmEdgeCases:
    def test_disconnect_all_no_arg(self, client: TestClient) -> None:
        # Connect at least one device first
        client.post("/api/v1/focuscalm/connect", json={"user_id": "u1"})
        client.post("/api/v1/focuscalm/connect", json={"user_id": "u2"})
        # Disconnect without device_id parameter — covers the disconnect-all branch
        r = client.post("/api/v1/focuscalm/disconnect")
        assert r.status_code == 200
        body = r.json()
        assert body["disconnected"] is True
        assert "removed_count" in body

    def test_calibrate_unknown_device(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/focuscalm/calibrate?device_id=nonexistent",
            json={"user_id": "u1", "duration_seconds": 30},
        )
        assert r.status_code == 404

    def test_calibrate_no_device_id(self, client: TestClient) -> None:
        # Calibrate without device_id — covers the no-device-id branch
        r = client.post(
            "/api/v1/focuscalm/calibrate",
            json={"user_id": "u1", "duration_seconds": 30},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["device_id"] == "fc_default"

    def test_session_stop_unknown_session(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/focuscalm/session/stop",
            json={"session_id": "nonexistent_session"},
        )
        assert r.status_code == 404

    def test_get_device_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v1/focuscalm/device/nonexistent_device")
        assert r.status_code == 404
