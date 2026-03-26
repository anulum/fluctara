# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fastapi.testclient import TestClient

import fluctara.api.v1.devices as devices_mod
from fluctara.devices.manager import DeviceManager
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _fresh_client():
    devices_mod._manager = DeviceManager()
    c = TestClient(create_app())
    _tok = create_token("test", _AUTH_SECRET)
    c.headers["Authorization"] = f"Bearer {_tok}"
    return c


def test_get_catalog():
    client = _fresh_client()
    r = client.get("/api/v1/devices/catalog")
    assert r.status_code == 200
    devices = r.json()["devices"]
    assert len(devices) >= 6
    types = {d["device_type"] for d in devices}
    assert "synthetic_eeg" in types


def test_connect_synthetic_eeg():
    client = _fresh_client()
    r = client.post("/api/v1/devices/connect", json={"device_type": "synthetic_eeg"})
    assert r.status_code == 200
    assert r.json()["status"] == "connected"
    assert "device_id" in r.json()
    devices_mod._manager.disconnect(r.json()["device_id"])


def test_connect_unknown_device_returns_400():
    client = _fresh_client()
    r = client.post("/api/v1/devices/connect", json={"device_type": "nonexistent"})
    assert r.status_code == 400


def test_disconnect_returns_200():
    client = _fresh_client()
    r = client.post("/api/v1/devices/connect", json={"device_type": "synthetic_eeg"})
    device_id = r.json()["device_id"]
    r = client.post("/api/v1/devices/disconnect", json={"device_id": device_id})
    assert r.status_code == 200
    assert r.json()["status"] == "disconnected"


def test_disconnect_bad_id_returns_404():
    client = _fresh_client()
    r = client.post("/api/v1/devices/disconnect", json={"device_id": "bad_id"})
    assert r.status_code == 404


def test_get_status():
    client = _fresh_client()
    r = client.get("/api/v1/devices/status")
    assert r.status_code == 200
    assert "connections" in r.json()
