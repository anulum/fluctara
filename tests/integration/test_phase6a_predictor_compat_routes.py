# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Predictor and Phase 6A Compatibility Tests
"""Focused coverage for standalone predictor and Phase 6A compatibility routes."""

from __future__ import annotations


def test_predictor_routes_reuse_arsis_service(client):
    status = client.get("/api/v2/predictor/status")
    assert status.status_code == 200
    assert status.json()["service"] == "arsis"

    recommendation = client.post(
        "/api/v2/predictor/recommend",
        json={"user_id": "predictor_user", "requested_goal": "focus", "num_recommendations": 2},
    )
    assert recommendation.status_code == 200
    data = recommendation.json()
    assert data["target_goal"] == "focus"
    assert len(data["recommendations"]) <= 2


def test_phase6a_eeg_session_flow(client):
    devices = client.get("/api/v2/eeg/devices")
    assert devices.status_code == 200
    assert any(item["device_type"] == "simulated" for item in devices.json()["devices"])

    connect = client.post("/api/v2/eeg/connect", json={"device_type": "simulated"})
    assert connect.status_code == 200

    start = client.post("/api/v2/eeg/session/start", json={"target_frequency": 10.0})
    assert start.status_code == 200
    session_id = start.json()["session_id"]
    assert session_id

    state = client.get("/api/v2/eeg/session/state")
    assert state.status_code == 200
    assert state.json()["recording"] is True
    assert "dominant_band" in state.json()["state"]

    stop = client.post("/api/v2/eeg/session/stop")
    assert stop.status_code == 200
    assert stop.json()["session_id"] == session_id
    assert stop.json()["average_entrainment"] >= 0


def test_phase6a_gamma_lifecycle_and_safety(client):
    presets = client.get("/api/v2/gamma/presets")
    assert presets.status_code == 200
    preset_ids = {item["id"] for item in presets.json()["presets"]}
    assert "genus_40hz" in preset_ids

    safety = client.post(
        "/api/v2/gamma/safety-check",
        json={"preset_id": "genus_40hz", "user_conditions": ["epilepsy"]},
    )
    assert safety.status_code == 200
    assert safety.json()["safe"] is False

    start = client.post("/api/v2/gamma/session/start", json={"preset_id": "genus_40hz"})
    assert start.status_code == 200
    session_id = start.json()["session_id"]
    assert session_id

    state = client.get("/api/v2/gamma/session/state")
    assert state.status_code == 200
    assert state.json()["active_session"] is True

    audio = client.get("/api/v2/gamma/session/audio-params")
    assert audio.status_code == 200
    assert audio.json()["active"] is True
    assert audio.json()["params"]["beat_frequency_hz"] == 40.0

    pause = client.post("/api/v2/gamma/session/pause")
    assert pause.status_code == 200
    assert pause.json()["status"] == "paused"

    resume = client.post("/api/v2/gamma/session/resume")
    assert resume.status_code == 200
    assert resume.json()["status"] == "active"

    stop = client.post("/api/v2/gamma/session/stop")
    assert stop.status_code == 200
    assert stop.json()["success"] is True

    history = client.get("/api/v2/gamma/history")
    assert history.status_code == 200
    assert history.json()["sessions"]


def test_phase6a_effectiveness_baseline_and_stats_flow(client):
    metrics = client.get("/api/v2/effectiveness/metrics")
    assert metrics.status_code == 200
    assert metrics.json()["metrics"]

    baseline = client.post(
        "/api/v2/effectiveness/baseline",
        json={
            "user_id": "eff_user",
            "heart_rate_avg": 70.0,
            "hrv_rmssd": 40.0,
            "hrv_sdnn": 50.0,
            "stress_index": 55.0,
            "coherence_ratio": 0.3,
            "alpha_power": 12.0,
            "theta_power": 8.0,
        },
    )
    assert baseline.status_code == 200
    assert baseline.json()["success"] is True

    baseline_get = client.get("/api/v2/effectiveness/baseline/eff_user")
    assert baseline_get.status_code == 200
    assert baseline_get.json()["has_baseline"] is True

    score = client.post(
        "/api/v2/effectiveness/calculate",
        json={
            "session_id": "eff_session_1",
            "user_id": "eff_user",
            "goal": "relaxation",
            "measurements": [
                {
                    "timestamp": "2026-04-08T00:00:00+00:00",
                    "hrv_rmssd": 45.0,
                    "hrv_sdnn": 56.0,
                    "stress_index": 45.0,
                    "coherence_ratio": 0.45,
                    "alpha_power": 16.0,
                    "theta_power": 10.0,
                    "entrainment_ratio": 0.72,
                    "is_entrained": True,
                },
                {
                    "timestamp": "2026-04-08T00:01:00+00:00",
                    "hrv_rmssd": 48.0,
                    "hrv_sdnn": 58.0,
                    "stress_index": 42.0,
                    "coherence_ratio": 0.5,
                    "alpha_power": 17.5,
                    "theta_power": 11.0,
                    "entrainment_ratio": 0.78,
                    "is_entrained": True,
                },
            ],
            "session_data": {"duration_s": 600, "target_duration_s": 600, "completed": True},
        },
    )
    assert score.status_code == 200
    score_data = score.json()
    assert 0 <= score_data["overall_score"] <= 100
    assert score_data["session_id"] == "eff_session_1"
    assert "metrics" in score_data

    session = client.get("/api/v2/effectiveness/session/eff_session_1")
    assert session.status_code == 200
    assert session.json()["session_id"] == "eff_session_1"

    stats = client.get("/api/v2/effectiveness/statistics/eff_user")
    assert stats.status_code == 200
    assert stats.json()["session_count"] >= 1
