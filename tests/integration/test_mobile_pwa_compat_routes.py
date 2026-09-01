# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mobile PWA Compat Routes Tests
"""Integration tests for the /api/v3/mobile-pwa/* compat routes (``mobilepwacompat``).

Relocated from the dissolved test_batch_a_compat_routes.py bucket, which was the
sole cover of this module's route handlers (manifest, service worker, config,
health, register-device, quick-session).
"""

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


class TestMobilePwaCompat:
    def test_manifest(self, client: TestClient) -> None:
        r = client.get("/api/v3/mobile-pwa/manifest.json")
        assert r.status_code == 200
        body = r.json()
        assert body["name"] == "Fluctara — SCPN Audio Engine"
        assert body["description"] == (
            "Rust-first SCPN audio engine with biometric feedback and Python"
        )
        assert body["display"] == "standalone"

    def test_service_worker(self, client: TestClient) -> None:
        r = client.get("/api/v3/mobile-pwa/service-worker.js")
        assert r.status_code == 200
        assert "ServiceWorker".lower() in r.text.lower() or "addEventListener" in r.text

    def test_config(self, client: TestClient) -> None:
        r = client.get("/api/v3/mobile-pwa/config")
        assert r.status_code == 200
        body = r.json()
        assert body["api_version"] == "v3"
        assert body["features"]["offline_mode"] is True

    def test_health(self, client: TestClient) -> None:
        r = client.get("/api/v3/mobile-pwa/health")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "healthy"

    def test_register_device(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/mobile-pwa/register-device",
            json={"device_id": "test123", "platform": "ios", "push_token": "abc"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["success"] is True
        assert body["push_token_registered"] is True

    def test_quick_session(self, client: TestClient) -> None:
        r = client.get("/api/v3/mobile-pwa/quick-session")
        assert r.status_code == 200
        body = r.json()
        assert len(body["presets"]) >= 3
