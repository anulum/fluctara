# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Phase 14 and Space-Weather Compatibility Tests
"""Focused coverage for standalone adaptive and space-weather compatibility routes."""

from __future__ import annotations


def test_phase14_adaptive_profile_record_and_optimize_flow(client):
    profile = client.get("/api/v2/phase14/adaptive/profile/adaptive_user")
    assert profile.status_code == 200
    assert profile.json()["profile"]["response_pattern"] == "multimodal"
    assert profile.json()["profile"]["sessions_analyzed"] == 0

    for index in range(3):
        recorded = client.post(
            "/api/v2/phase14/adaptive/record-session",
            json={
                "session_id": f"adaptive-session-{index}",
                "user_id": "adaptive_user",
                "protocol_name": "deep_relaxation",
                "duration_seconds": 900 + index * 60,
                "phases_completed": 4,
                "total_phases": 4,
                "peak_entrainment": 74 + index * 4,
                "average_entrainment": 62 + index * 5,
                "final_entrainment": 58 + index * 4,
                "peak_coherence": 0.71 + index * 0.05,
                "average_coherence": 0.58 + index * 0.04,
                "modality_scores": {
                    "audio_binaural": 0.82,
                    "haptic_apollo": 0.76,
                    "visual_geometric": 0.61,
                },
                "user_rating": 0.8,
                "user_comfort": 0.74,
                "parameters": {
                    "intensity": 0.58 + index * 0.05,
                    "ramp_duration": 34 + index * 4,
                    "frequency_offset": 0.05 * index,
                    "adaptation_rate": 0.12,
                    "phase_duration_multiplier": 1.05 + index * 0.08,
                    "alpha_peak": 10.2,
                },
            },
        )
        assert recorded.status_code == 200
        assert recorded.json()["success"] is True

    insights = client.get("/api/v2/phase14/adaptive/insights/adaptive_user")
    assert insights.status_code == 200
    insights_data = insights.json()
    assert insights_data["sessions_completed"] == 3
    assert insights_data["best_modality"] == "audio_binaural"

    optimize = client.post(
        "/api/v2/phase14/adaptive/optimize",
        json={
            "user_id": "adaptive_user",
            "protocol_name": "deep_relaxation",
            "goal": "deep_state",
        },
    )
    assert optimize.status_code == 200
    optimize_data = optimize.json()
    assert optimize_data["base_protocol"] == "deep_relaxation"
    assert "intensity" in optimize_data["optimized_parameters"]
    assert "ramp_duration" in optimize_data["optimized_parameters"]
    assert optimize_data["confidence"] >= 0.0
    assert optimize_data["rationale"]

    recommendations = client.get(
        "/api/v2/phase14/adaptive/recommend/adaptive_user",
        params={"target_state": "theta", "max_modalities": 3},
    )
    assert recommendations.status_code == 200
    recommendation_items = recommendations.json()["recommendations"]
    assert 1 <= len(recommendation_items) <= 3
    assert "modality" in recommendation_items[0]


def test_phase14_adaptive_generate_export_and_import_flow(client):
    # Identity comes from the bearer token; a body/path user_id cannot target
    # another account, so the whole flow stays scoped to the token user.
    generated = client.post(
        "/api/v2/phase14/adaptive/generate",
        json={
            "user_id": "adaptive_user",
            "target_state": "theta",
            "duration_minutes": 20,
            "goal": "deep_state",
        },
    )
    assert generated.status_code == 200
    generated_data = generated.json()
    assert generated_data["user_id"] == "test_user"
    assert generated_data["phases"]
    assert generated_data["adaptation_strategy"] == "pid"

    exported = client.get("/api/v2/phase14/adaptive/export/ignored")
    assert exported.status_code == 200
    export_data = exported.json()
    assert export_data["profile"]["user_id"] == "test_user"
    assert export_data["session_count"] >= 0

    edited = export_data
    edited["profile"] = dict(export_data["profile"])
    edited["profile"]["intensity_preference"] = 0.77

    imported = client.post("/api/v2/phase14/adaptive/import", json=edited)
    assert imported.status_code == 200
    assert imported.json()["success"] is True

    profile = client.get("/api/v2/phase14/adaptive/profile/ignored")
    assert profile.status_code == 200
    assert profile.json()["profile"]["intensity_preference"] == 0.77


def test_space_weather_standalone_compat_routes(client):
    current = client.get("/api/v2/space-weather/current")
    assert current.status_code == 200
    current_data = current.json()
    assert current_data["source"] == "simulated"
    assert "kp_index" in current_data
    assert "schumann_resonance" in current_data
    assert "consciousness_correlation" in current_data

    kp = client.get("/api/v2/space-weather/kp")
    assert kp.status_code == 200
    kp_data = kp.json()
    assert "kp_value" in kp_data
    assert kp_data["source"] == "simulated"

    schumann = client.get("/api/v2/space-weather/schumann")
    assert schumann.status_code == 200
    schumann_data = schumann.json()
    assert schumann_data["frequency_hz"] > 0
    assert "deviation_percent" in schumann_data

    recommendations = client.get("/api/v2/space-weather/recommendations")
    assert recommendations.status_code == 200
    recommendations_data = recommendations.json()
    assert "recommended_frequencies" in recommendations_data
    assert "geomagnetic_activity" in recommendations_data
