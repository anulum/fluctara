# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ARSIS Route Tests
"""Standalone-compatible ARSIS route coverage for FLUCTARA."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from fluctara.api.v1.privacy import reset_rights_store


@pytest.fixture()
def biometric_client(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """The suite client after it gave ``PUR-BIOMETRIC`` in a private rights store."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    granted = client.post(
        "/api/v1/privacy/consent", json={"purpose": "PUR-BIOMETRIC", "granted": True}
    )
    assert granted.status_code == 200, granted.text
    yield client
    reset_rights_store()


def test_arsis_status_v2_alias(client: TestClient) -> None:
    response = client.get("/api/v2/arsis/status")
    assert response.status_code == 200
    data = response.json()
    assert data["service"] == "arsis"
    assert "initialized" in data


def test_arsis_recommendations_accept_biometrics(biometric_client: TestClient) -> None:
    response = biometric_client.post(
        "/api/v2/arsis/recommendations",
        json={
            "user_id": "arsis_user",
            "biometrics": {
                "hrv_rmssd": 42.0,
                "stress_level": 62.0,
                "recovery_score": 68.0,
                "heart_rate": 72.0,
            },
            "num_recommendations": 3,
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert len(data["recommendations"]) <= 3
    assert data["recommendations"][0]["confidence"] <= 1.0
    assert "protocol_name" in data["recommendations"][0]


def test_arsis_preferences_bias_goal_selection(client: TestClient) -> None:
    pref = client.post(
        "/api/v2/arsis/preferences",
        json={
            "user_id": "pref_user",
            "preferred_goals": ["sleep", "relaxation"],
            "circadian_preferences": {"night_goal": "sleep"},
        },
    )
    assert pref.status_code == 200

    response = client.post(
        "/api/v2/arsis/recommendations",
        json={"user_id": "pref_user", "requested_goal": "sleep"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["target_goal"] == "sleep"
    assert any(rec["goal"] == "sleep" for rec in data["recommendations"])


def test_arsis_session_record_and_effectiveness_flow(client: TestClient) -> None:
    recs = client.post(
        "/api/v2/arsis/recommendations",
        json={"user_id": "workflow_user", "requested_goal": "focus"},
    )
    assert recs.status_code == 200
    recommendation = recs.json()["recommendations"][0]

    session = client.post(
        "/api/v2/arsis/session/record",
        json={
            "user_id": "workflow_user",
            "goal": recommendation["goal"],
            "protocol": recommendation["protocol_name"],
            "duration_minutes": recommendation["duration_minutes"],
            "frequency_hz": recommendation["frequency_hz"],
            "completed": True,
        },
    )
    assert session.status_code == 200
    session_data = session.json()
    assert session_data["status"] == "recorded"
    assert session_data["session_id"]

    effect = client.post(
        "/api/v2/arsis/effectiveness",
        json={
            "user_id": "workflow_user",
            "goal_or_protocol": recommendation["protocol_name"],
            "score": 0.82,
        },
    )
    assert effect.status_code == 200
    assert effect.json()["average_score"] >= 0.82

    stats = client.get("/api/v2/arsis/user/workflow_user/stats")
    assert stats.status_code == 200
    stats_data = stats.json()
    assert stats_data["total_sessions"] >= 1
    assert stats_data["average_effectiveness"] >= 0.82


def test_arsis_effectiveness_validates_score_range(client: TestClient) -> None:
    response = client.post(
        "/api/v2/arsis/effectiveness",
        json={"user_id": "bad_score", "goal_or_protocol": "beta_focus", "score": 1.5},
    )
    assert response.status_code == 422


def test_arsis_goals_include_standalone_core_targets(client: TestClient) -> None:
    response = client.get("/api/v2/arsis/goals")
    assert response.status_code == 200
    goals = response.json()["goals"]
    goal_ids = {goal["id"] for goal in goals}
    assert {"focus", "relaxation", "sleep", "meditation"} <= goal_ids


def test_arsis_protocols_include_frequency_metadata(client: TestClient) -> None:
    response = client.get("/api/v2/arsis/protocols")
    assert response.status_code == 200
    protocols = response.json()["protocols"]
    assert protocols
    assert "frequency_hz" in protocols[0]
    assert "internal_protocol_id" in protocols[0]


def test_arsis_v1_and_v2_paths_match_for_status(client: TestClient) -> None:
    v1 = client.get("/api/v1/arsis/status")
    v2 = client.get("/api/v2/arsis/status")
    assert v1.status_code == 200
    assert v2.status_code == 200
    assert v1.json()["service"] == v2.json()["service"] == "arsis"
