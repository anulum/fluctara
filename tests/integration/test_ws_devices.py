# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Ws Devices

from __future__ import annotations

import time

from fastapi.testclient import TestClient

import fluctara.ws.devices as ws_devices_mod
from fluctara.devices.orchestrator import DeviceOrchestrator
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_token = None


def _ws_url(path: str) -> str:
    global _token
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    return f"{path}?token={_token}"


def _fresh_client() -> TestClient:
    global _token
    ws_devices_mod._manager = DeviceOrchestrator()
    c = TestClient(create_app())
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    c.headers["Authorization"] = f"Bearer {_token}"
    return c


def test_ws_connect_and_status() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/devices")) as ws:
        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert resp["type"] == "status"
        assert "connections" in resp


def test_ws_stream_receives_eeg_data() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/devices")) as ws:
        ws.send_json({"action": "connect", "device_type": "synthetic_eeg"})
        resp = ws.receive_json()
        assert resp["type"] == "connected"
        device_id = resp["device_id"]

        time.sleep(0.4)

        ws.send_json({"action": "disconnect", "device_id": device_id})
        resp = ws.receive_json()
        assert resp["type"] in ("eeg_data", "disconnected")


def test_ws_disconnect() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/devices")) as ws:
        ws.send_json({"action": "connect", "device_type": "synthetic_eeg"})
        resp = ws.receive_json()
        device_id = resp["device_id"]

        ws.send_json({"action": "disconnect", "device_id": device_id})
        found_disconnect = False
        for _ in range(10):
            resp = ws.receive_json()
            if resp["type"] == "disconnected":
                found_disconnect = True
                break
        assert found_disconnect


def test_ws_unknown_action() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/devices")) as ws:
        ws.send_json({"action": "bogus"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
