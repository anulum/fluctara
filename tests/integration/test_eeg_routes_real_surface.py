# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — EEG route real-surface tests
"""Authenticated EEG device and session lifecycle through the public HTTP API."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.eeg_compat import SIMULATED_BASIS
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceCategory
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_APP = create_app()


def _client(user_id: str) -> TestClient:
    """Return a client authenticated as ``user_id``."""
    client = TestClient(_APP)
    token = create_token(user_id, _AUTH_SECRET)
    client.headers["Authorization"] = f"Bearer {token}"
    return client


def test_device_catalogue_and_brainwave_bands_are_available() -> None:
    """Devices list the simulated source first and every catalogued EEG with its status."""
    client = _client("eeg-catalogue-user")

    devices = client.get("/api/v2/eeg/devices")
    bands = client.get("/api/v2/eeg/bands")

    assert devices.status_code == 200
    listed = devices.json()["devices"]
    assert listed[0]["device_type"] == "simulated"
    assert listed[0]["connects_here"] is True
    physical = {d["device_type"]: d for d in listed[1:]}
    catalogued = {
        info.device_type.value: info
        for info in DEVICE_CATALOG.values()
        if info.category is DeviceCategory.EEG
    }
    assert set(physical) == set(catalogued)
    assert physical["muse_2"]["connects_here"] is False
    assert physical["muse_2"]["integration"] == "adapter_implemented_unqualified"
    assert physical["synthetic_eeg"]["connects_here"] is True
    assert devices.json()["connected"] is False
    assert devices.json()["recording"] is False
    assert bands.status_code == 200
    assert bands.json()["bands"]


def test_invalid_device_and_disconnected_session_operations_fail_closed() -> None:
    """An unknown type is 400 and session operations without a connection fail."""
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


@pytest.mark.parametrize(
    "device_type", ["muse_2", "openbci_cyton", "emotiv_insight", " FocusCalm "]
)
def test_physical_eeg_is_refused_and_leaves_nothing_connected(device_type: str) -> None:
    """A physical EEG type is 501 with the route and catalogue requirements."""
    client = _client("eeg-physical-user")

    refused = client.post(
        "/api/v2/eeg/connect", json={"device_type": device_type, "port": "/dev/x"}
    )

    assert refused.status_code == 501
    body = refused.json()
    catalogued = device_type.strip().lower()
    assert body["provider"] == catalogued
    assert body["integration"] == "not_integrated"
    assert body["requirement"].startswith("This route records only the simulated source")
    assert (
        DEVICE_CATALOG[next(t for t in DEVICE_CATALOG if t.value == catalogued)]
        .paths[0]
        .requirement
        in body["requirement"]
    )
    assert "/dev/x" not in refused.text
    assert client.get("/api/v2/eeg/devices").json()["connected"] is False


def test_simulated_device_session_round_trip() -> None:
    """A simulated session records labelled snapshots and a labelled summary."""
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
    snapshot = state.json()["state"]
    assert snapshot["device_type"] == "synthetic_eeg"
    assert snapshot["simulated"] is True
    assert snapshot["basis"] == SIMULATED_BASIS
    assert snapshot["peak_frequency_hz"] == 10.0
    assert snapshot["dominant_band"] == "alpha"
    assert active_summary.json()["active_session"] is True
    assert active_summary.json()["summary"]["simulated"] is True
    assert stopped.status_code == 200
    assert stopped.json()["session_id"] == started.json()["session_id"]
    assert stopped.json()["simulated"] is True
    assert stopped.json()["basis"] == SIMULATED_BASIS
    assert final_summary.json()["active_session"] is False
    assert final_summary.json()["summary"]["is_active"] is False
    assert disconnected.json() == {"success": True, "message": "Device disconnected"}
    assert client.get("/api/v2/eeg/devices").json()["connected"] is False
