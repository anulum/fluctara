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


@pytest.fixture(autouse=True)
def _biometric_choice_given(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests exercise the bridge; the biometric choice has its own tests."""
    monkeypatch.setattr(
        "fluctara.api.v1.vibranaentrainmentcompat.require_biometric_choice", lambda user_id: None
    )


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
        assert body["visual_freq_hz"] <= 3.0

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
        assert body["safety_limit_hz"] == 3.0

    def test_recommended_settings(self, client: TestClient) -> None:
        r = client.get(
            "/api/v2/vibrana-entrainment/recommended-settings?goal=focus&session_duration_minutes=30"
        )
        assert r.status_code == 200
        body = r.json()
        assert body["goal"] == "focus"
        assert body["settings"]["mode"] == "focus"


class TestVibranaEntrainmentSyncModes:
    """Cover all sync_mode branches in _calculate_visual_params."""

    def test_direct_mode(self, client: TestClient) -> None:
        client.post(
            "/api/v2/vibrana-entrainment/configure",
            json={
                "sync_mode": "direct",
                "phase_offset": 0.0,
                "biometric_override": False,
                "harmonic_divisor": 2,
            },
        )
        r = client.post(
            "/api/v2/vibrana-entrainment/sync/audio",
            json={"audio_freq": 12.0, "coherence": 0.5, "amplitude": 0.5},
        )
        assert r.status_code == 200
        # direct 12 Hz -> folded by 1:4 into sub-3 Hz breathing (3.0 Hz)
        assert r.json()["visual_freq_hz"] == 3.0
        assert r.json()["clamped"] is True
        assert r.json()["octave_divisor"] == 4

    def test_phase_locked_mode(self, client: TestClient) -> None:
        client.post(
            "/api/v2/vibrana-entrainment/configure",
            json={
                "sync_mode": "phase_locked",
                "phase_offset": 0.5,
                "biometric_override": False,
                "harmonic_divisor": 2,
            },
        )
        r = client.post(
            "/api/v2/vibrana-entrainment/sync/audio",
            json={"audio_freq": 8.0, "coherence": 0.6, "amplitude": 0.5},
        )
        assert r.status_code == 200
        # 8.0 Hz -> folded by 1:4 into 2.0 Hz
        assert r.json()["visual_freq_hz"] == 2.0

    def test_biometric_adaptive_with_low_hrv(self, client: TestClient) -> None:
        client.post(
            "/api/v2/vibrana-entrainment/configure",
            json={
                "sync_mode": "biometric_adaptive",
                "phase_offset": 0.0,
                "biometric_override": True,
                "harmonic_divisor": 2,
            },
        )
        r = client.post(
            "/api/v2/vibrana-entrainment/sync/audio-biometric",
            json={
                "audio": {"audio_freq": 10.0, "coherence": 0.5, "amplitude": 0.5},
                "biometrics": {"hrv_rmssd": 20.0},
            },
        )
        assert r.status_code == 200
        # 10 / 2 * (20/50 → clamped to 0.5) = 2.5
        assert r.json()["visual_freq_hz"] == pytest.approx(2.5, rel=0.01)

    def test_biometric_adaptive_with_high_hrv(self, client: TestClient) -> None:
        client.post(
            "/api/v2/vibrana-entrainment/configure",
            json={
                "sync_mode": "biometric_adaptive",
                "phase_offset": 0.0,
                "biometric_override": True,
                "harmonic_divisor": 2,
            },
        )
        r = client.post(
            "/api/v2/vibrana-entrainment/sync/audio-biometric",
            json={
                "audio": {"audio_freq": 10.0, "coherence": 0.5, "amplitude": 0.5},
                "biometrics": {"hrv_rmssd": 100.0},
            },
        )
        assert r.status_code == 200
        # 10 / 2 * 1.5 (clamped) = 7.5 -> folded by 1:4 to 1.875 Hz
        assert r.json()["visual_freq_hz"] == pytest.approx(1.875, rel=0.01)

    def test_biometric_adaptive_no_biometrics(self, client: TestClient) -> None:
        client.post(
            "/api/v2/vibrana-entrainment/configure",
            json={
                "sync_mode": "biometric_adaptive",
                "phase_offset": 0.0,
                "biometric_override": False,
                "harmonic_divisor": 2,
            },
        )
        r = client.post(
            "/api/v2/vibrana-entrainment/sync/audio-biometric",
            json={"audio": {"audio_freq": 10.0, "coherence": 0.5, "amplitude": 0.5}},
        )
        assert r.status_code == 200
        # 10 / 2 = 5.0 -> folded by 1:2 to 2.5 Hz
        assert r.json()["visual_freq_hz"] == 2.5

    def test_visual_freq_capped_at_safety_limit(self, client: TestClient) -> None:
        client.post(
            "/api/v2/vibrana-entrainment/configure",
            json={
                "sync_mode": "direct",
                "phase_offset": 0.0,
                "biometric_override": False,
                "harmonic_divisor": 1,
            },
        )
        r = client.post(
            "/api/v2/vibrana-entrainment/sync/audio",
            json={"audio_freq": 50.0, "coherence": 0.5, "amplitude": 0.5},
        )
        assert r.status_code == 200
        assert r.json()["visual_freq_hz"] <= 3.0

    def test_recommended_settings_default_goal_fallback(self, client: TestClient) -> None:
        r = client.get(
            "/api/v2/vibrana-entrainment/recommended-settings?goal=unknown_goal&session_duration_minutes=20"
        )
        assert r.status_code == 200
        body = r.json()
        # Falls back to relaxation preset
        assert body["settings"]["mode"] == "meditation"

    def test_recommended_settings_sleep(self, client: TestClient) -> None:
        r = client.get(
            "/api/v2/vibrana-entrainment/recommended-settings?goal=sleep&session_duration_minutes=30"
        )
        assert r.status_code == 200
        body = r.json()
        assert body["settings"]["mode"] == "meditation"
        assert body["settings"]["base_visual_freq"] == 2.0


class TestVibranaEntrainmentFeedback:
    def test_feedback_high_score(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/vibrana-entrainment/feedback",
            json={"visual_clarity": 0.9, "perceived_intensity": 0.85, "comfort": 0.95},
        )
        assert r.status_code == 200
        body = r.json()
        assert "Increase" in body["recommendation"]

    def test_feedback_low_score(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/vibrana-entrainment/feedback",
            json={"visual_clarity": 0.2, "perceived_intensity": 0.2, "comfort": 0.3},
        )
        assert r.status_code == 200
        body = r.json()
        assert "Reduce" in body["recommendation"]

    def test_feedback_medium_score(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/vibrana-entrainment/feedback",
            json={"visual_clarity": 0.5, "perceived_intensity": 0.5, "comfort": 0.5},
        )
        assert r.status_code == 200
        assert "Maintain" in r.json()["recommendation"]
