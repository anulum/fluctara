# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Immersive Compat Routes Tests
"""Integration tests for /api/v3/immersive/* compatibility routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.immersive.compat import get_immersive_compat_service
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    # Reduce sample rate so audio generation fits within CI's 30s timeout.
    get_immersive_compat_service()._sample_rate = 100
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


class TestImmersiveCompat:
    def test_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/immersive/status")
        assert r.status_code == 200
        body = r.json()
        assert body["available"] is True
        assert body["phase"] == 38
        assert "supported" in body

    def test_spatial_audio_orbit(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/immersive/spatial-audio",
            json={"duration_minutes": 1, "journey_type": "orbit", "base_frequency": 200},
        )
        assert r.status_code == 200
        assert r.headers["content-type"] == "audio/wav"
        assert r.content[:4] == b"RIFF"
        assert len(r.content) > 1000

    def test_spatial_audio_invalid_journey(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/immersive/spatial-audio",
            json={"duration_minutes": 1, "journey_type": "INVALID", "base_frequency": 200},
        )
        assert r.status_code == 422

    def test_colored_noise_pink(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/immersive/colored-noise",
            json={"duration_minutes": 1, "noise_color": "pink", "volume": 0.3},
        )
        assert r.status_code == 200
        assert r.content[:4] == b"RIFF"

    def test_colored_noise_brown(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/immersive/colored-noise",
            json={"duration_minutes": 1, "noise_color": "brown", "volume": 0.5},
        )
        assert r.status_code == 200
        assert r.content[:4] == b"RIFF"

    def test_asmr(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/immersive/asmr",
            json={"duration_minutes": 5, "trigger_type": "rain", "intensity": 0.5},  # ge=5
        )
        assert r.status_code == 200
        assert r.content[:4] == b"RIFF"

    def test_journey(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/immersive/journey",
            json={"duration_minutes": 10, "theme": "forest", "intensity": 0.6},  # ge=10
        )
        assert r.status_code == 200
        assert r.content[:4] == b"RIFF"

    def test_bone_conduction_optimize_low(self, client: TestClient) -> None:
        r = client.get("/api/v3/immersive/bone-conduction/optimize?base_frequency=100")
        assert r.status_code == 200
        body = r.json()
        assert body["base_frequency"] == 100
        assert body["recommended_eq"]["low_shelf_db"] > 0

    def test_bone_conduction_optimize_high(self, client: TestClient) -> None:
        r = client.get("/api/v3/immersive/bone-conduction/optimize?base_frequency=400")
        assert r.status_code == 200
        body = r.json()
        assert body["recommended_amplitude"] < 0.7

    def test_bone_conduction_out_of_range(self, client: TestClient) -> None:
        r = client.get("/api/v3/immersive/bone-conduction/optimize?base_frequency=10")
        assert r.status_code == 422
