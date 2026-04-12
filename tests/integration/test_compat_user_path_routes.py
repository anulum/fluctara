# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Compatibility User Path Route Tests
"""Focused coverage for legacy CCW Standalone user-path route compatibility."""

from __future__ import annotations


def test_analytics_goal_routes_support_explicit_user_paths(client):
    create = client.post(
        "/api/v1/analytics/goals",
        json={
            "user_id": "compat_analytics",
            "goal_type": "sessions",
            "target_value": 12,
            "target_days": 30,
        },
    )
    assert create.status_code == 200

    listed = client.get("/api/v1/analytics/goals/compat_analytics")
    assert listed.status_code == 200
    assert "goals" in listed.json()


def test_spaceweather_supports_explicit_user_paths(client):
    correlations = client.get("/api/v1/spaceweather/correlations/compat_sw")
    assert correlations.status_code == 200
    assert correlations.json()["user_id"] == "compat_sw"

    recommendations = client.get("/api/v1/spaceweather/recommendations/compat_sw")
    assert recommendations.status_code == 200
    assert recommendations.json()["user_id"] == "compat_sw"


def test_voiceai_twin_supports_explicit_user_paths(client):
    created = client.post(
        "/api/v1/voiceai/twin/compat_twin",
        json={"stress": 0.8, "energy": 0.3, "focus": 0.4},
    )
    assert created.status_code == 200
    assert abs(created.json()["stress_level"] - 0.8) < 0.01

    loaded = client.get("/api/v1/voiceai/twin/compat_twin")
    assert loaded.status_code == 200
    assert abs(loaded.json()["energy_level"] - 0.3) < 0.01
    assert "recommended_protocol" in loaded.json()


def test_education_supports_explicit_user_paths(client):
    completed = client.post(
        "/api/v1/education/lessons/safety_guide/complete",
        params={"user_id": "compat_edu"},
    )
    assert completed.status_code == 200

    progress = client.get("/api/v1/education/progress/compat_edu")
    assert progress.status_code == 200
    assert "progress" in progress.json()
    assert "completion_pct" in progress.json()
    assert progress.json()["completion_pct"] > 0

    next_lesson = client.get("/api/v1/education/next/compat_edu")
    assert next_lesson.status_code == 200


def test_wellnessai_dashboard_supports_explicit_user_path(client):
    response = client.get("/api/v1/wellnessai/dashboard/compat_wellness")
    assert response.status_code == 200
    assert response.json()["user_id"] == "compat_wellness"
