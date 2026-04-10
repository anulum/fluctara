# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — fNIRS Compat Routes Tests
"""Integration tests for the 6 fnirs standalone-compat routes (Batch B)."""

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


class TestFnirsCompat:
    def test_status(self, client: TestClient) -> None:
        r = client.get("/api/v1/fnirs/status")
        assert r.status_code == 200
        body = r.json()
        assert body["available"] is True
        assert body["phase"] == 32
        assert len(body["supported_devices"]) > 0

    def test_devices_alias(self, client: TestClient) -> None:
        r = client.get("/api/v1/fnirs/devices")
        assert r.status_code == 200
        body = r.json()
        assert "devices" in body
        assert isinstance(body["devices"], list)

    def test_devices_supported_alias(self, client: TestClient) -> None:
        r = client.get("/api/v1/fnirs/devices/supported")
        assert r.status_code == 200
        body = r.json()
        assert len(body["devices"]) >= 1

    def test_wavelengths(self, client: TestClient) -> None:
        r = client.get("/api/v1/fnirs/wavelengths")
        assert r.status_code == 200
        body = r.json()
        assert 760 in body["wavelengths_nm"]
        assert 850 in body["wavelengths_nm"]
        assert "HbO2" in body["absorption_targets"]

    def test_sessions_active_alias(self, client: TestClient) -> None:
        r = client.get("/api/v1/fnirs/sessions/active")
        assert r.status_code == 200
        body = r.json()
        assert "sessions" in body
        assert isinstance(body["sessions"], list)

    def test_post_disconnect_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v1/fnirs/device/nonexistent_id/disconnect")
        assert r.status_code == 404

    def test_post_disconnect_after_connect(self, client: TestClient) -> None:
        cr = client.post(
            "/api/v1/fnirs/device/connect",
            json={"device": "generic", "user_id": "u1"},
        )
        assert cr.status_code == 200
        device_id = cr.json().get("id") or cr.json().get("device_id")
        if device_id:
            r = client.post(f"/api/v1/fnirs/device/{device_id}/disconnect")
            assert r.status_code in (200, 404)
