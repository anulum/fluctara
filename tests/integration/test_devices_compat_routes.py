# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Devices Compat Routes Tests
"""Integration tests for the 28+ devices standalone-compat routes (Batch B)."""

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


class TestDevicesV1:
    def test_scan(self, client: TestClient) -> None:
        r = client.post("/api/v1/devices/scan")
        assert r.status_code == 200
        assert "found" in r.json()

    def test_full_lifecycle(self, client: TestClient) -> None:
        c = client.post("/api/v1/devices/dev_test1/connect", json={"user_id": "u1"})
        assert c.status_code == 200
        # list
        r = client.get("/api/v1/devices")
        assert r.status_code == 200
        # dashboard
        r2 = client.get("/api/v1/devices/dashboard")
        assert r2.status_code == 200
        assert "categories" in r2.json()
        # health
        r3 = client.get("/api/v1/devices/dev_test1/health")
        assert r3.status_code == 200
        # all health
        r4 = client.get("/api/v1/devices/health")
        assert r4.status_code == 200
        # data
        r5 = client.get("/api/v1/devices/dev_test1/data")
        assert r5.status_code == 200
        assert "metrics" in r5.json()
        # aggregated
        r6 = client.get("/api/v1/devices/data/aggregated")
        assert r6.status_code == 200
        # stream start/stop
        r7 = client.post("/api/v1/devices/dev_test1/stream/start")
        assert r7.status_code == 200
        assert r7.json()["streaming"] is True
        r8 = client.post("/api/v1/devices/dev_test1/stream/stop")
        assert r8.status_code == 200
        # disconnect
        r9 = client.post("/api/v1/devices/dev_test1/disconnect")
        assert r9.status_code == 200

    def test_health_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v1/devices/nonexistent/health")
        assert r.status_code == 404

    def test_data_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v1/devices/nonexistent/data")
        assert r.status_code == 404


class TestDevicesV3:
    def test_available(self, client: TestClient) -> None:
        r = client.get("/api/v3/devices/available")
        assert r.status_code == 200
        assert "categories" in r.json()

    def test_eeg_supported(self, client: TestClient) -> None:
        r = client.get("/api/v3/devices/eeg/supported")
        assert r.status_code == 200
        devices = r.json()["devices"]
        assert any(d["name"] == "FocusCalm" for d in devices)

    def test_ble_scan(self, client: TestClient) -> None:
        r = client.get("/api/v3/devices/ble/scan")
        assert r.status_code == 200
        assert len(r.json()["devices"]) >= 1

    def test_eeg_connect_disconnect(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/devices/eeg/connect",
            json={"device_name": "FocusCalm", "port": None},
        )
        assert r.status_code == 200
        device_id = r.json()["device_id"]
        r2 = client.post(
            "/api/v3/devices/eeg/disconnect",
            json={"device_id": device_id},
        )
        assert r2.status_code == 200

    def test_ble_connect_disconnect(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/devices/ble/connect",
            json={"address": "AA:BB:CC:DD:EE:99"},
        )
        assert r.status_code == 200
        device_id = r.json()["device_id"]
        r2 = client.post(
            "/api/v3/devices/ble/disconnect",
            json={"device_id": device_id},
        )
        assert r2.status_code == 200

    def test_disconnect_all(self, client: TestClient) -> None:
        r = client.post("/api/v3/devices/disconnect-all")
        assert r.status_code == 200
        assert r.json()["disconnected_all"] is True

    def test_stream_global(self, client: TestClient) -> None:
        r = client.post("/api/v3/devices/stream/start", json={})
        assert r.status_code == 200
        r2 = client.post("/api/v3/devices/stream/stop", json={})
        assert r2.status_code == 200

    def test_data_endpoints(self, client: TestClient) -> None:
        for path in ("data/current", "data/eeg", "data/hrv", "data/heart-rate"):
            r = client.get(f"/api/v3/devices/{path}")
            assert r.status_code == 200, path

    def test_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/devices/status")
        assert r.status_code == 200
        body = r.json()
        assert body["available"] is True
        assert body["service"] == "Hardware Bridge"

    def test_calibrate(self, client: TestClient) -> None:
        r = client.post("/api/v3/devices/calibrate", json={"duration_seconds": 30})
        assert r.status_code == 200
        body = r.json()
        assert "calibration_id" in body
        assert "baseline" in body

    def test_libraries_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/devices/libraries/status")
        assert r.status_code == 200
        assert "libraries" in r.json()

    def test_serial_ports(self, client: TestClient) -> None:
        r = client.get("/api/v3/devices/serial-ports")
        assert r.status_code == 200
        assert "ports" in r.json()
