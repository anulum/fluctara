# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

import time

from fastapi.testclient import TestClient

import fluctara.ws.devices as ws_devices_mod
from fluctara.devices.manager import DeviceManager
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _fresh_client():
    ws_devices_mod._manager = DeviceManager()
    c = TestClient(create_app())
    _tok = create_token("test", _AUTH_SECRET)
    c.headers["Authorization"] = f"Bearer {_tok}"
    return c


def test_ws_connect_and_status():
    client = _fresh_client()
    with client.websocket_connect("/ws/devices") as ws:
        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert resp["type"] == "status"
        assert "connections" in resp


def test_ws_stream_receives_eeg_data():
    client = _fresh_client()
    with client.websocket_connect("/ws/devices") as ws:
        ws.send_json({"action": "connect", "device_type": "synthetic_eeg"})
        resp = ws.receive_json()
        assert resp["type"] == "connected"
        device_id = resp["device_id"]

        time.sleep(0.4)

        ws.send_json({"action": "disconnect", "device_id": device_id})
        resp = ws.receive_json()
        assert resp["type"] in ("eeg_data", "disconnected")


def test_ws_disconnect():
    client = _fresh_client()
    with client.websocket_connect("/ws/devices") as ws:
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


def test_ws_unknown_action():
    client = _fresh_client()
    with client.websocket_connect("/ws/devices") as ws:
        ws.send_json({"action": "bogus"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
