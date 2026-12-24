# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Predictor Compatibility Route Tests
"""Named authenticated HTTP contracts for every standalone predictor route."""

from __future__ import annotations

from collections.abc import Callable

from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token, get_auth_secret

_SESSION = {
    "goal": "focus",
    "protocol": "alpha_10hz",
    "duration_minutes": 12,
    "frequency_hz": 10.0,
    "completed": True,
}


def test_predictor_status_reports_arsis_runtime(client: TestClient) -> None:
    response = client.get("/api/v2/predictor/status")

    assert response.status_code == 200
    assert response.json()["service"] == "arsis"


def test_predictor_recommendation_uses_biometric_context(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    path = "/api/v2/predictor/recommend"
    request = {
        "biometrics": {"heart_rate": 68.0, "stress_level": 24.0},
        "requested_goal": "focus",
        "num_recommendations": 2,
    }
    assert client.post(path, json={"requested_goal": "focus"}).status_code == 200
    refused = client.post(path, json=request)
    assert refused.status_code == 403
    assert refused.json()["detail"]["reason"] == "missing_grant"
    grant_biometrics("test_user")
    response = client.post(path, json=request)

    assert response.status_code == 200
    body = response.json()
    assert body["user_id"] == "test_user"
    assert body["target_goal"] == "focus"
    assert len(body["recommendations"]) == 2


def test_predictor_session_record_uses_authenticated_owner(client: TestClient) -> None:
    response = client.post("/api/v2/predictor/session/record", json=_SESSION)

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "recorded"
    assert body["user_id"] == "test_user"
    assert body["protocol"] == "alpha_10hz"


def test_predictor_effectiveness_record_updates_series(client: TestClient) -> None:
    response = client.post(
        "/api/v2/predictor/effectiveness/record",
        json={"goal_or_protocol": "focus", "score": 0.84},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "recorded"
    assert body["user_id"] == "test_user"
    assert body["score"] == 0.84


def test_predictor_preferences_update_authenticated_profile(client: TestClient) -> None:
    response = client.put(
        "/api/v2/predictor/preferences",
        json={
            "preferred_goals": ["focus", "relaxation"],
            "circadian_preferences": {"morning_goal": "focus"},
            "sensitivity_profile": {"audio": 0.7},
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["user_id"] == "test_user"
    assert body["preferred_goals"] == ["focus", "relaxation"]
    assert body["circadian_preferences"]["morning_goal"] == "focus"


def test_predictor_stats_ignore_foreign_path_identity(client: TestClient) -> None:
    path = "/api/v2/predictor/user/another-user/stats"
    other = {"Authorization": f"Bearer {create_token('another-user', get_auth_secret())}"}
    other_before = client.get(path, headers=other).json()
    assert other_before["user_id"] == "another-user"
    before = client.get("/api/v2/predictor/user/test_user/stats").json()
    recorded = client.post("/api/v2/predictor/session/record", json=_SESSION)
    assert recorded.status_code == 200
    response = client.get(path)

    assert response.status_code == 200
    body = response.json()
    assert body["user_id"] == "test_user"
    assert body["total_sessions"] >= 1
    assert body["total_sessions"] == before["total_sessions"] + 1
    other_after = client.get(path, headers=other).json()
    assert other_after["total_sessions"] == other_before["total_sessions"]


def test_predictor_goals_expose_supported_catalogue(client: TestClient) -> None:
    response = client.get("/api/v2/predictor/goals")

    assert response.status_code == 200
    goals = response.json()["goals"]
    assert goals
    assert {item["id"] for item in goals} >= {"focus", "relaxation"}


def test_predictor_protocols_expose_supported_catalogue(client: TestClient) -> None:
    response = client.get("/api/v2/predictor/protocols")

    assert response.status_code == 200
    protocols = response.json()["protocols"]
    assert protocols
    assert all(item["protocol_name"] for item in protocols)
