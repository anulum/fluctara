# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Adaptive Compatibility Tests
"""Focused coverage for standalone-compatible adaptive entrainment routes."""

from __future__ import annotations


def test_adaptive_routes_support_session_baseline_sampling_and_summary(client):
    status = client.get("/api/v2/adaptive/status")
    assert status.status_code == 200
    status_data = status.json()
    assert status_data["service"] == "adaptive_entrainment"
    assert "adaptive_frequency" in status_data["features"]
    assert "moderate" in status_data["adaptation_modes"]

    bands = client.get("/api/v2/adaptive/frequency-bands")
    assert bands.status_code == 200
    bands_data = bands.json()
    assert bands_data["bands"]["alpha"]["low"] == 8.0
    assert bands_data["bands"]["alpha"]["high"] == 12.0
    assert bands_data["target_bands"]["relaxation"] == "alpha"

    created = client.post(
        "/api/v2/adaptive/session/create",
        json={
            "session_id": "adaptive-compat-1",
            "target_frequency": 10.0,
            "target_band": "alpha",
            "adaptation_mode": "moderate",
            "initial_intensity": 0.5,
        },
    )
    assert created.status_code == 200
    created_data = created.json()
    assert created_data["current_state"] == "not_started"
    assert created_data["target_band"] == "alpha"
    assert created_data["baseline_ready"] is False

    started = client.post("/api/v2/adaptive/session/adaptive-compat-1/start")
    assert started.status_code == 200
    assert started.json()["state"] == "ramping_up"

    baseline = client.post(
        "/api/v2/adaptive/session/adaptive-compat-1/baseline",
        json={"session_id": "adaptive-compat-1", "duration_seconds": 3},
    )
    assert baseline.status_code == 200
    baseline_data = baseline.json()
    assert baseline_data["baseline_set"] is True
    assert baseline_data["baseline_samples"] == 12
    assert baseline_data["average_powers"]["alpha"] > 0

    responsiveness = client.put(
        "/api/v2/adaptive/session/adaptive-compat-1/responsiveness",
        json={"session_id": "adaptive-compat-1", "level": 0.9},
    )
    assert responsiveness.status_code == 200
    assert responsiveness.json()["responsiveness"] == 0.9

    weak_sample = client.post(
        "/api/v2/adaptive/session/adaptive-compat-1/sample",
        json={
            "session_id": "adaptive-compat-1",
            "eeg_data": {
                "band_powers": {
                    "delta": 24.0,
                    "theta": 19.0,
                    "alpha": 11.0,
                    "smr": 8.0,
                    "beta": 13.0,
                    "gamma": 4.0,
                },
                "dominant_frequency": 7.6,
                "signal_quality": 0.96,
            },
        },
    )
    assert weak_sample.status_code == 200
    weak_data = weak_sample.json()
    assert weak_data["response"]["response_level"] in {"no_response", "weak", "moderate"}
    assert weak_data["adaptation"] is not None
    assert weak_data["adaptation"]["adjustment_type"] in {
        "intensity_increase",
        "frequency_shift",
        "hold_steady",
    }

    strong_sample = client.post(
        "/api/v2/adaptive/session/adaptive-compat-1/sample",
        json={
            "session_id": "adaptive-compat-1",
            "eeg_data": {
                "band_powers": {
                    "delta": 18.0,
                    "theta": 12.0,
                    "alpha": 39.0,
                    "smr": 9.0,
                    "beta": 11.0,
                    "gamma": 3.0,
                },
                "dominant_frequency": 10.1,
                "signal_quality": 0.98,
            },
        },
    )
    assert strong_sample.status_code == 200
    strong_data = strong_sample.json()
    assert strong_data["response"]["response_level"] in {"strong", "optimal"}
    assert strong_data["current_frequency"] >= 8.0

    state = client.get("/api/v2/adaptive/session/adaptive-compat-1/state")
    assert state.status_code == 200
    state_data = state.json()
    assert state_data["baseline_ready"] is True
    assert state_data["samples_processed"] == 2
    assert state_data["responsiveness"] == 0.9
    assert state_data["total_adaptations"] >= 1

    stopped = client.post("/api/v2/adaptive/session/adaptive-compat-1/stop")
    assert stopped.status_code == 200
    stopped_data = stopped.json()
    assert stopped_data["baseline_ready"] is True
    assert stopped_data["samples_processed"] == 2
    assert stopped_data["adaptation_history"]
    assert stopped_data["peak_response_level"] in {"moderate", "strong", "optimal"}


def test_adaptive_routes_validate_errors(client):
    invalid = client.post(
        "/api/v2/adaptive/session/create",
        json={
            "session_id": "adaptive-invalid",
            "target_frequency": 10.0,
            "target_band": "bogus",
            "adaptation_mode": "moderate",
            "initial_intensity": 0.5,
        },
    )
    assert invalid.status_code == 400

    missing = client.get("/api/v2/adaptive/session/does-not-exist/state")
    assert missing.status_code == 404
