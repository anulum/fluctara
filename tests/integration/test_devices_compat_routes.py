# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Devices Compat Routes Multi-Angle Tests
"""Sophisticated multi-angle integration tests for /api/v1/devices/* and
/api/v3/devices/*. Covers happy paths, edge cases, error paths, state
transitions, idempotency, isolation between v1/v3, validation boundaries,
and the synthesised data shape contract."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.devicescompat as devices_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    devices_module._devices.clear()
    devices_module._streaming.clear()
    devices_module._device_owner.clear()


# ===========================================================================
# Phase 13: /api/v1/devices/*
# ===========================================================================


class TestDevicesV1Catalog:
    def test_scan_returns_consistent_shape(self, client: TestClient) -> None:
        r = client.post("/api/v1/devices/scan")
        assert r.status_code == 200
        body = r.json()
        assert "found" in body
        assert isinstance(body["found"], list)
        for entry in body["found"]:
            assert "name" in entry
            assert "address" in entry
            assert "rssi" in entry
            assert isinstance(entry["rssi"], int)
            assert entry["rssi"] < 0  # rssi is negative dBm

    def test_list_empty_initial(self, client: TestClient) -> None:
        r = client.get("/api/v1/devices")
        assert r.status_code == 200
        assert r.json()["devices"] == []

    def test_dashboard_empty_state(self, client: TestClient) -> None:
        r = client.get("/api/v1/devices/dashboard")
        assert r.status_code == 200
        body = r.json()
        assert body["total"] == 0
        assert body["connected"] == 0
        assert body["categories"] == {"eeg": 0, "ble": 0, "wearable": 0}

    def test_health_aggregate_empty(self, client: TestClient) -> None:
        r = client.get("/api/v1/devices/health")
        assert r.status_code == 200
        assert r.json()["devices"] == []


class TestDevicesV1Lifecycle:
    def test_connect_first_time_creates_device(self, client: TestClient) -> None:
        r = client.post("/api/v1/devices/dev_a/connect", json={"user_id": "u1"})
        assert r.status_code == 200
        body = r.json()
        assert body["device_id"] == "dev_a"
        assert body["connected"] is True
        assert body["user_id"] == "test_user"

    def test_connect_existing_reactivates(self, client: TestClient) -> None:
        # Pre-create device via direct manipulation matching internal state
        client.post("/api/v1/devices/dev_b/connect", json={"user_id": "u1"})
        # Disconnect
        client.post("/api/v1/devices/dev_b/disconnect")
        # Reconnect should hit the existing-device branch (line 124)
        r = client.post("/api/v1/devices/dev_b/connect", json={"user_id": "u2"})
        assert r.status_code == 200
        assert r.json()["connected"] is True

    def test_disconnect_unknown_device(self, client: TestClient) -> None:
        r = client.post("/api/v1/devices/nonexistent_xx/disconnect")
        assert r.status_code == 404

    def test_disconnect_idempotent(self, client: TestClient) -> None:
        client.post("/api/v1/devices/dev_c/connect", json={"user_id": "u1"})
        r1 = client.post("/api/v1/devices/dev_c/disconnect")
        assert r1.status_code == 200
        # Second disconnect still hits the same code path
        r2 = client.post("/api/v1/devices/dev_c/disconnect")
        assert r2.status_code == 200

    def test_dashboard_after_connect(self, client: TestClient) -> None:
        client.post("/api/v1/devices/dev_d/connect", json={"user_id": "u1"})
        r = client.get("/api/v1/devices/dashboard")
        assert r.status_code == 200
        body = r.json()
        assert body["total"] == 1
        assert body["connected"] == 1

    def test_health_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v1/devices/nonexistent/health")
        assert r.status_code == 404

    def test_health_known(self, client: TestClient) -> None:
        client.post("/api/v1/devices/dev_e/connect", json={"user_id": "u1"})
        r = client.get("/api/v1/devices/dev_e/health")
        assert r.status_code == 200
        body = r.json()
        assert body["device_id"] == "dev_e"
        assert "battery_pct" in body
        assert "rssi" in body
        assert body["connected"] is True

    def test_data_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v1/devices/nonexistent/data")
        assert r.status_code == 404

    def test_data_known_returns_metrics(self, client: TestClient) -> None:
        client.post("/api/v1/devices/dev_f/connect", json={"user_id": "u1"})
        r = client.get("/api/v1/devices/dev_f/data")
        assert r.status_code == 200
        body = r.json()
        assert body["device_id"] == "dev_f"
        assert "metrics" in body
        assert "heart_rate" in body["metrics"]
        assert 50 < body["metrics"]["heart_rate"] < 90

    def test_aggregated_data(self, client: TestClient) -> None:
        client.post("/api/v1/devices/dev_g/connect", json={"user_id": "u1"})
        r = client.get("/api/v1/devices/data/aggregated")
        assert r.status_code == 200
        body = r.json()
        assert body["device_count"] == 1


class TestDevicesV1Streaming:
    def test_stream_start_unknown_device(self, client: TestClient) -> None:
        r = client.post("/api/v1/devices/nonexistent/stream/start")
        assert r.status_code == 404

    def test_stream_stop_unknown_device(self, client: TestClient) -> None:
        r = client.post("/api/v1/devices/nonexistent/stream/stop")
        assert r.status_code == 404

    def test_stream_start_then_stop(self, client: TestClient) -> None:
        client.post("/api/v1/devices/dev_h/connect", json={"user_id": "u1"})
        r1 = client.post("/api/v1/devices/dev_h/stream/start")
        assert r1.status_code == 200
        assert r1.json()["streaming"] is True
        r2 = client.post("/api/v1/devices/dev_h/stream/stop")
        assert r2.status_code == 200
        assert r2.json()["streaming"] is False


# ===========================================================================
# Phase 16: /api/v3/devices/*
# ===========================================================================


class TestDevicesV3Catalog:
    def test_available_categories(self, client: TestClient) -> None:
        r = client.get("/api/v3/devices/available")
        assert r.status_code == 200
        body = r.json()
        assert "eeg" in body["categories"]
        assert "ble" in body["categories"]

    def test_eeg_supported_known_models(self, client: TestClient) -> None:
        r = client.get("/api/v3/devices/eeg/supported")
        assert r.status_code == 200
        names = {d["name"] for d in r.json()["devices"]}
        assert {"FocusCalm", "Muse 2", "OpenBCI Cyton", "Mendi"}.issubset(names)

    def test_ble_scan_returns_addresses(self, client: TestClient) -> None:
        r = client.get("/api/v3/devices/ble/scan")
        assert r.status_code == 200
        for d in r.json()["devices"]:
            assert "address" in d
            assert d["address"].count(":") == 5

    def test_libraries_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/devices/libraries/status")
        assert r.status_code == 200
        libs = r.json()["libraries"]
        assert "brainflow" in libs
        assert "bleak" in libs

    def test_serial_ports_format(self, client: TestClient) -> None:
        r = client.get("/api/v3/devices/serial-ports")
        assert r.status_code == 200
        for p in r.json()["ports"]:
            assert "path" in p
            assert "description" in p


class TestDevicesV3Connect:
    def test_eeg_connect_creates_device(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/devices/eeg/connect",
            json={"device_name": "Muse 2", "port": "/dev/ttyUSB0"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["type"] == "eeg"
        assert body["model"] == "Muse 2"
        assert body["connected"] is True
        assert body["port"] == "/dev/ttyUSB0"

    def test_ble_connect_creates_device(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/devices/ble/connect",
            json={"address": "AA:BB:CC:DD:EE:99"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["type"] == "ble"
        assert body["address"] == "AA:BB:CC:DD:EE:99"

    def test_eeg_disconnect_by_id(self, client: TestClient) -> None:
        cr = client.post(
            "/api/v3/devices/eeg/connect",
            json={"device_name": "OpenBCI Cyton", "port": None},
        )
        device_id = cr.json()["device_id"]
        r = client.post(
            "/api/v3/devices/eeg/disconnect",
            json={"device_id": device_id},
        )
        assert r.status_code == 200
        assert r.json()["device_id"] == device_id

    def test_eeg_disconnect_all_branch(self, client: TestClient) -> None:
        client.post("/api/v3/devices/eeg/connect", json={"device_name": "Muse 2"})
        client.post("/api/v3/devices/eeg/connect", json={"device_name": "OpenBCI Cyton"})
        r = client.post("/api/v3/devices/eeg/disconnect", json={})
        assert r.status_code == 200
        assert "count" in r.json()

    def test_ble_disconnect_by_id(self, client: TestClient) -> None:
        cr = client.post(
            "/api/v3/devices/ble/connect",
            json={"address": "AA:BB:CC:DD:EE:01"},
        )
        device_id = cr.json()["device_id"]
        r = client.post(
            "/api/v3/devices/ble/disconnect",
            json={"device_id": device_id},
        )
        assert r.status_code == 200

    def test_ble_disconnect_all_branch(self, client: TestClient) -> None:
        client.post("/api/v3/devices/ble/connect", json={"address": "AA:BB:CC:DD:EE:02"})
        r = client.post("/api/v3/devices/ble/disconnect", json={})
        assert r.status_code == 200
        assert "count" in r.json()

    def test_disconnect_all(self, client: TestClient) -> None:
        client.post("/api/v3/devices/eeg/connect", json={"device_name": "Muse 2"})
        client.post("/api/v3/devices/ble/connect", json={"address": "AA:BB:CC:DD:EE:03"})
        r = client.post("/api/v3/devices/disconnect-all")
        assert r.status_code == 200
        assert r.json()["disconnected_all"] is True
        assert r.json()["count"] == 2


class TestDevicesV3Streaming:
    def test_stream_start_global(self, client: TestClient) -> None:
        client.post("/api/v3/devices/eeg/connect", json={"device_name": "Muse 2"})
        r = client.post("/api/v3/devices/stream/start", json={})
        assert r.status_code == 200
        assert r.json()["streaming"] is True

    def test_stream_start_by_id(self, client: TestClient) -> None:
        cr = client.post("/api/v3/devices/eeg/connect", json={"device_name": "Muse 2"})
        device_id = cr.json()["device_id"]
        r = client.post("/api/v3/devices/stream/start", json={"device_id": device_id})
        assert r.status_code == 200
        assert r.json()["device_id"] == device_id

    def test_stream_start_unknown_id(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/devices/stream/start",
            json={"device_id": "nonexistent_xx"},
        )
        assert r.status_code == 404

    def test_stream_stop_global(self, client: TestClient) -> None:
        client.post("/api/v3/devices/eeg/connect", json={"device_name": "Muse 2"})
        client.post("/api/v3/devices/stream/start", json={})
        r = client.post("/api/v3/devices/stream/stop", json={})
        assert r.status_code == 200
        assert r.json()["streaming"] is False

    def test_stream_stop_by_id(self, client: TestClient) -> None:
        cr = client.post("/api/v3/devices/eeg/connect", json={"device_name": "Muse 2"})
        device_id = cr.json()["device_id"]
        client.post("/api/v3/devices/stream/start", json={"device_id": device_id})
        r = client.post("/api/v3/devices/stream/stop", json={"device_id": device_id})
        assert r.status_code == 200
        assert r.json()["device_id"] == device_id

    def test_stream_stop_unknown_id(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/devices/stream/stop",
            json={"device_id": "nonexistent_xx"},
        )
        assert r.status_code == 404


class TestDevicesV3DataStreams:
    def test_current_data_shape(self, client: TestClient) -> None:
        r = client.get("/api/v3/devices/data/current")
        assert r.status_code == 200
        body = r.json()
        assert "samples" in body
        for key in ("eeg_uv", "ppg", "hrv_rmssd"):
            assert key in body["samples"]

    def test_eeg_data_4_channels(self, client: TestClient) -> None:
        r = client.get("/api/v3/devices/data/eeg")
        assert r.status_code == 200
        channels = r.json()["channels"]
        assert len(channels) == 4
        for ch in channels:
            assert len(ch) == 10

    def test_hrv_data_metrics(self, client: TestClient) -> None:
        r = client.get("/api/v3/devices/data/hrv")
        assert r.status_code == 200
        body = r.json()
        assert "rmssd" in body
        assert "sdnn" in body

    def test_heart_rate_in_physiological_range(self, client: TestClient) -> None:
        r = client.get("/api/v3/devices/data/heart-rate")
        assert r.status_code == 200
        bpm = r.json()["bpm"]
        assert 40 < bpm < 200


class TestDevicesV3Status:
    def test_status_initial(self, client: TestClient) -> None:
        r = client.get("/api/v3/devices/status")
        assert r.status_code == 200
        body = r.json()
        assert body["service"] == "Hardware Bridge"
        assert body["devices_total"] == 0
        assert body["devices_connected"] == 0
        assert body["devices_streaming"] == 0

    def test_status_after_connect_and_stream(self, client: TestClient) -> None:
        cr = client.post("/api/v3/devices/eeg/connect", json={"device_name": "Muse 2"})
        device_id = cr.json()["device_id"]
        client.post("/api/v3/devices/stream/start", json={"device_id": device_id})
        r = client.get("/api/v3/devices/status")
        assert r.status_code == 200
        body = r.json()
        assert body["devices_total"] == 1
        assert body["devices_connected"] == 1
        assert body["devices_streaming"] == 1


class TestDevicesV3Calibration:
    def test_calibrate_default(self, client: TestClient) -> None:
        r = client.post("/api/v3/devices/calibrate", json={"duration_seconds": 30})
        assert r.status_code == 200
        body = r.json()
        assert "calibration_id" in body
        assert body["device_id"] == "all"
        assert "baseline" in body
        assert "noise_floor_uv" in body["baseline"]

    def test_calibrate_with_device(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/devices/calibrate",
            json={"device_id": "dev_x", "duration_seconds": 60},
        )
        assert r.status_code == 200
        assert r.json()["device_id"] == "dev_x"

    def test_calibrate_validation_too_short(self, client: TestClient) -> None:
        r = client.post("/api/v3/devices/calibrate", json={"duration_seconds": 5})
        assert r.status_code == 422

    def test_calibrate_validation_too_long(self, client: TestClient) -> None:
        r = client.post("/api/v3/devices/calibrate", json={"duration_seconds": 1000})
        assert r.status_code == 422
