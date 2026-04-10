# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — VIBRANA-Entrainment Compat Routes Tests
"""Integration tests for the 7 vibrana-entrainment standalone-compat routes."""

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


class TestVibranaEntrainmentCompat:
    def test_status(self, client: TestClient) -> None:
        r = client.get("/api/v2/vibrana-entrainment/status")
        assert r.status_code == 200
        body = r.json()
        assert body["service"] == "VIBRANA-Entrainment Bridge"
        assert "available_sync_modes" in body

    def test_sync_audio(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/vibrana-entrainment/sync/audio",
            json={"audio_freq": 10.0, "coherence": 0.6, "amplitude": 0.5},
        )
        assert r.status_code == 200
        body = r.json()
        assert "visual_freq_hz" in body
        assert body["visual_freq_hz"] <= 15.0

    def test_sync_audio_biometric(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/vibrana-entrainment/sync/audio-biometric",
            json={
                "audio": {"audio_freq": 8.0, "coherence": 0.5, "amplitude": 0.4},
                "biometrics": {"hrv_rmssd": 45.0, "heart_rate": 65},
            },
        )
        assert r.status_code == 200
        assert "visual_freq_hz" in r.json()

    def test_configure(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/vibrana-entrainment/configure",
            json={
                "sync_mode": "sub_harmonic",
                "phase_offset": 0.25,
                "biometric_override": True,
                "harmonic_divisor": 4,
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["sync_mode"] == "sub_harmonic"
        assert body["harmonic_divisor"] == 4

    def test_configure_invalid_mode(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/vibrana-entrainment/configure",
            json={
                "sync_mode": "BOGUS",
                "phase_offset": 0.0,
                "biometric_override": False,
                "harmonic_divisor": 2,
            },
        )
        assert r.status_code == 200
        assert "error" in r.json()

    def test_feedback(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/vibrana-entrainment/feedback",
            json={
                "visual_clarity": 0.8,
                "perceived_intensity": 0.7,
                "comfort": 0.9,
                "notes": "Felt great",
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert "feedback_score" in body
        assert "recommendation" in body

    def test_frequency_bands(self, client: TestClient) -> None:
        r = client.get("/api/v2/vibrana-entrainment/frequency-bands")
        assert r.status_code == 200
        body = r.json()
        assert len(body["bands"]) == 5
        assert body["safety_limit_hz"] == 15.0

    def test_recommended_settings(self, client: TestClient) -> None:
        r = client.get(
            "/api/v2/vibrana-entrainment/recommended-settings?goal=focus&session_duration_minutes=30"
        )
        assert r.status_code == 200
        body = r.json()
        assert body["goal"] == "focus"
        assert body["settings"]["mode"] == "focus"
