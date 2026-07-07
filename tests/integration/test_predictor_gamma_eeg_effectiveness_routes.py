# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Predictor, Gamma, EEG, and Effectiveness Compatibility Tests
"""Happy-path coverage for the standalone predictor and the gamma, EEG, and
effectiveness compatibility routes."""

from __future__ import annotations

from fluctara.api.v1 import eeg_compat, effectiveness_compat, gamma_compat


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


def test_eeg_session_flow(client):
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


def test_gamma_lifecycle_and_safety(client):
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


def test_effectiveness_baseline_and_stats_flow(client):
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


def test_gamma_static_catalogues(client):
    assert client.get("/api/v2/gamma/modalities").json()["modalities"]
    assert client.get("/api/v2/gamma/audio-methods").json()["methods"]
    assert client.get("/api/v2/gamma/visual-patterns").json()["patterns"]
    contras = client.get("/api/v2/gamma/contraindications")
    assert contras.status_code == 200
    assert isinstance(contras.json(), list)
    valid = client.get("/api/v2/gamma/presets/genus_40hz")
    assert valid.status_code == 200
    assert valid.json()["config"]["frequency_hz"] == 40.0
    assert client.get("/api/v2/gamma/presets/does_not_exist").status_code == 404


def test_gamma_custom_config_update_and_visual_frame(client):
    gamma_compat._gamma_services.pop("test_user", None)
    # No active session: state/update/visual-frame/audio-params report inactive.
    assert client.get("/api/v2/gamma/session/state").json()["active_session"] is False
    assert client.post("/api/v2/gamma/session/update").json()["active_session"] is False
    assert client.get("/api/v2/gamma/session/visual-frame").json()["active"] is False
    assert client.get("/api/v2/gamma/session/audio-params").json()["active"] is False
    # A custom config (no preset) starts a session; update + visual-frame then work.
    start = client.post(
        "/api/v2/gamma/session/start", json={"custom_config": {"frequency_hz": 40.0}}
    )
    assert start.status_code == 200
    # A custom_config merges onto the genus_40hz base (which seeds the id), so the
    # frequency override lands while the preset id is inherited.
    assert start.json()["config"]["frequency_hz"] == 40.0
    assert client.post("/api/v2/gamma/session/update").json()["active_session"] is True
    frame = client.get("/api/v2/gamma/session/visual-frame?timestamp=1.0")
    assert frame.status_code == 200
    assert frame.json()["active"] is True
    assert 0.0 <= frame.json()["frame"]["brightness"] <= 1.0
    client.post("/api/v2/gamma/session/stop")


def test_gamma_start_blocked_by_contraindication(client):
    gamma_compat._gamma_services.pop("test_user", None)
    blocked = client.post(
        "/api/v2/gamma/session/start",
        json={"preset_id": "genus_40hz", "user_conditions": ["epilepsy"]},
    )
    assert blocked.status_code == 400


def test_eeg_bands_summary_and_disconnect(client):
    eeg_compat._eeg_services.pop("test_user", None)
    assert client.get("/api/v2/eeg/bands").json()["bands"]
    # No device connected: start is rejected and summary/stop report no session.
    assert (
        client.post("/api/v2/eeg/session/start", json={"target_frequency": 10.0}).status_code == 400
    )
    assert client.get("/api/v2/eeg/session/summary").json()["active_session"] is False
    assert client.post("/api/v2/eeg/session/stop").status_code == 400
    client.post("/api/v2/eeg/connect", json={"device_type": "simulated"})
    client.post("/api/v2/eeg/session/start", json={"target_frequency": 10.0})
    assert client.get("/api/v2/eeg/session/summary").json()["active_session"] is True
    client.post("/api/v2/eeg/session/stop")
    last = client.get("/api/v2/eeg/session/summary")
    assert last.json()["summary"]["is_active"] is False
    assert client.post("/api/v2/eeg/disconnect").json()["success"] is True
    assert client.get("/api/v2/eeg/devices").json()["connected"] is False


def test_eeg_invalid_device_rejected(client):
    eeg_compat._eeg_services.pop("test_user", None)
    assert (
        client.post("/api/v2/eeg/connect", json={"device_type": "nonexistent"}).status_code == 400
    )


def test_effectiveness_levels_and_goals(client):
    assert client.get("/api/v2/effectiveness/levels").json()["levels"]
    assert client.get("/api/v2/effectiveness/goals").json()["goals"]


def test_effectiveness_trend_over_multiple_sessions(client):
    effectiveness_compat._effectiveness_service = None
    # A caller with no stored baseline or sessions reads empty defaults.
    assert client.get("/api/v2/effectiveness/baseline/nobody").json()["has_baseline"] is False
    assert client.get("/api/v2/effectiveness/statistics/nobody").json()["session_count"] == 0
    for i in range(4):
        payload = {
            "session_id": f"trend_{i}",
            "user_id": "ignored",
            "goal": "relaxation",
            "measurements": [
                {
                    "hrv_rmssd": 40.0 + 5.0 * i,
                    "hrv_sdnn": 50.0,
                    "stress_index": 60.0 - 5.0 * i,
                    "coherence_ratio": 0.3 + 0.05 * i,
                    "alpha_power": 12.0,
                    "theta_power": 8.0,
                    "entrainment_ratio": 0.5 + 0.1 * i,
                    "is_entrained": True,
                }
            ],
            "session_data": {"duration_s": 600, "target_duration_s": 600, "completed": True},
        }
        assert client.post("/api/v2/effectiveness/calculate", json=payload).status_code == 200
    stats = client.get("/api/v2/effectiveness/statistics/whoever").json()
    assert stats["session_count"] == 4
    assert stats["trend"] in {"improving", "declining", "stable"}
    assert "level_distribution" in stats


def test_gamma_pause_resume_edge_cases(client):
    gamma_compat._gamma_services.pop("test_user", None)
    client.post("/api/v2/gamma/session/start", json={"preset_id": "genus_40hz"})
    # Resume on a live (never-paused) session is a no-op reporting the live status.
    assert client.post("/api/v2/gamma/session/resume").json()["status"] == "active"
    assert client.post("/api/v2/gamma/session/pause").json()["status"] == "paused"
    # Pausing an already-paused session is idempotent.
    assert client.post("/api/v2/gamma/session/pause").json()["status"] == "paused"
    # Stopping while paused folds the paused interval into the total.
    assert client.post("/api/v2/gamma/session/stop").json()["status"] == "completed"
