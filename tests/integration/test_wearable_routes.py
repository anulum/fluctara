# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Wearable Routes

from __future__ import annotations

from fastapi.testclient import TestClient

import fluctara.api.v1.devices as devices_mod
from fluctara.devices.orchestrator import DeviceOrchestrator
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _fresh_client() -> TestClient:
    devices_mod._manager = DeviceOrchestrator()
    c = TestClient(create_app())
    _tok = create_token("test", _AUTH_SECRET)
    c.headers["Authorization"] = f"Bearer {_tok}"
    return c


def test_catalog_includes_wearables() -> None:
    client = _fresh_client()
    r = client.get("/api/v1/devices/catalog")
    assert r.status_code == 200
    types = {d["device_type"] for d in r.json()["devices"]}
    assert "oura_ring" in types
    assert "whoop_band" in types
    assert "generic_ble_hr" in types


def test_catalog_has_wearable_category() -> None:
    client = _fresh_client()
    r = client.get("/api/v1/devices/catalog")
    categories = {d["category"] for d in r.json()["devices"]}
    assert "wearable" in categories


def test_connect_unknown_wearable_returns_400() -> None:
    client = _fresh_client()
    r = client.post("/api/v1/devices/connect", json={"device_type": "unknown_wearable"})
    assert r.status_code == 400
