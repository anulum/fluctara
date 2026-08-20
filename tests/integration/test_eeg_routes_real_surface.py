# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — EEG route real-surface tests
"""Authenticated EEG device and session lifecycle through the public HTTP API."""

from __future__ import annotations

from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_APP = create_app()


def _client(user_id: str) -> TestClient:
    client = TestClient(_APP)
    token = create_token(user_id, _AUTH_SECRET)
    client.headers["Authorization"] = f"Bearer {token}"
    return client


def test_device_catalogue_and_brainwave_bands_are_available() -> None:
    client = _client("eeg-catalogue-user")

    devices = client.get("/api/v2/eeg/devices")
    bands = client.get("/api/v2/eeg/bands")

    assert devices.status_code == 200
    assert any(item["device_type"] == "simulated" for item in devices.json()["devices"])
    assert devices.json()["connected"] is False
    assert devices.json()["recording"] is False
    assert bands.status_code == 200
    assert bands.json()["bands"]


def test_invalid_device_and_disconnected_session_operations_fail_closed() -> None:
    client = _client("eeg-disconnected-user")

    invalid = client.post("/api/v2/eeg/connect", json={"device_type": "nonexistent"})
    start = client.post("/api/v2/eeg/session/start", json={"target_frequency": 10.0})
    state = client.get("/api/v2/eeg/session/state")
    summary = client.get("/api/v2/eeg/session/summary")
    stop = client.post("/api/v2/eeg/session/stop")

    assert invalid.status_code == 400
    assert start.status_code == 400
    assert start.json()["detail"] == "No device connected"
    assert state.json() == {"recording": False, "state": None}
    assert summary.json() == {"active_session": False, "summary": None}
    assert stop.status_code == 400


def test_simulated_device_session_round_trip() -> None:
    client = _client("eeg-session-user")

    connected = client.post(
        "/api/v2/eeg/connect",
        json={"device_type": "simulated", "port": "virtual"},
    )
    started = client.post(
        "/api/v2/eeg/session/start",
        json={"target_frequency": 10.0, "metadata": {"goal": "focus"}},
    )
    state = client.get("/api/v2/eeg/session/state")
    active_summary = client.get("/api/v2/eeg/session/summary")
    stopped = client.post("/api/v2/eeg/session/stop")
    final_summary = client.get("/api/v2/eeg/session/summary")
    disconnected = client.post("/api/v2/eeg/disconnect")

    assert connected.status_code == 200
    assert connected.json()["device_type"] == "simulated"
    assert started.status_code == 200
    assert started.json()["target_frequency"] == 10.0
    assert state.json()["recording"] is True
    assert "dominant_band" in state.json()["state"]
    assert active_summary.json()["active_session"] is True
    assert stopped.status_code == 200
    assert stopped.json()["session_id"] == started.json()["session_id"]
    assert final_summary.json()["active_session"] is False
    assert final_summary.json()["summary"]["is_active"] is False
    assert disconnected.json() == {"success": True, "message": "Device disconnected"}
    assert client.get("/api/v2/eeg/devices").json()["connected"] is False
