# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Protocols Compatibility Tests
"""Focused coverage for standalone-compatible clinical protocols routes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from fluctara.protocols.clinical_protocols_compat import (
    get_clinical_protocols_compat_service,
)


def test_clinical_protocol_routes_return_status_and_wav_payloads(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_clinical_protocols_compat_service(), "_sample_rate", 20)

    status = client.get("/api/v3/clinical-protocols/status")
    assert status.status_code == 200
    status_data = status.json()
    assert status_data["available"] is True
    assert status_data["status"]["phase"] == 36
    assert "gamma_40hz" in status_data["status"]["protocols"]

    gamma = client.post(
        "/api/v3/clinical-protocols/gamma",
        json={
            "duration_minutes": 5,
            "frequency": 40.0,
            "modulation_type": "continuous",
            "include_visual_cue": False,
        },
    )
    assert gamma.status_code == 200
    assert gamma.headers["content-type"] == "audio/wav"
    assert "filename=gamma_40.0hz_5.0min.wav" in gamma.headers["content-disposition"]
    assert len(gamma.content) > 44

    vagus = client.post(
        "/api/v3/clinical-protocols/vagus",
        json={
            "duration_minutes": 5,
            "protocol": "anti_stress",
            "intensity": "moderate",
        },
    )
    assert vagus.status_code == 200
    assert vagus.headers["content-type"] == "audio/wav"
    assert "filename=vagus_anti_stress_5.0min.wav" in vagus.headers["content-disposition"]
    assert len(vagus.content) > 44


def test_genus_prevention_routes_assess_reject_and_start(client: TestClient) -> None:
    info = client.get("/api/v3/clinical-protocols/genus/prevention/info")
    assert info.status_code == 200
    info_data = info.json()
    assert info_data["target_age"] == 55
    assert info_data["contraindications"]["absolute"]

    assessment = client.post(
        "/api/v3/clinical-protocols/genus/prevention/assess",
        json={"user_age": 61, "conditions": []},
    )
    assert assessment.status_code == 200
    assessment_data = assessment.json()
    assert assessment_data["eligible"] is True
    assert assessment_data["safety_check"]["safe_to_proceed"] is True

    rejected = client.post(
        "/api/v3/clinical-protocols/genus/prevention/start",
        json={"user_age": 40, "conditions": []},
    )
    assert rejected.status_code == 400
    rejected_data = rejected.json()
    assert rejected_data["error"] == "Not eligible for prevention protocol"
    assert rejected_data["eligibility"]["eligible"] is False

    started = client.post(
        "/api/v3/clinical-protocols/genus/prevention/start",
        json={"user_age": 61, "conditions": []},
    )
    assert started.status_code == 200
    started_data = started.json()
    assert started_data["success"] is True
    assert started_data["protocol_type"] == "prevention"
    assert started_data["target_demographic"] == "adults_55_plus"
    assert started_data["session"]["phase"] == "preparation"
    assert started_data["session"]["remaining_seconds"] == 3900


def test_genus_consistency_routes_track_streaks_metrics_and_recommendations(
    client: TestClient,
) -> None:
    user_id = "clinical-protocols-user"
    today = datetime.now(UTC).date()
    yesterday = today - timedelta(days=1)

    first = client.post(
        f"/api/v3/clinical-protocols/genus/record-session?user_id={user_id}",
        json={
            "session_id": "genus-session-1",
            "duration_minutes": 60,
            "completed": True,
            "modality": "audio_only",
            "date": yesterday.isoformat(),
        },
    )
    assert first.status_code == 200
    first_data = first.json()
    assert first_data["recorded"] is True
    assert first_data["updated_metrics"]["completed_sessions"] == 1

    second = client.post(
        f"/api/v3/clinical-protocols/genus/record-session?user_id={user_id}",
        json={
            "session_id": "genus-session-2",
            "duration_minutes": 60,
            "completed": True,
            "modality": "audio_only",
            "date": today.isoformat(),
        },
    )
    assert second.status_code == 200
    second_data = second.json()
    assert second_data["updated_metrics"]["optimal_duration_rate"] == 100.0

    consistency = client.get(f"/api/v3/clinical-protocols/genus/consistency/{user_id}")
    assert consistency.status_code == 200
    consistency_data = consistency.json()
    assert consistency_data["metrics"]["completed_sessions"] == 2
    assert consistency_data["metrics"]["streak"]["current_streak"] == 2

    streak = client.get(f"/api/v3/clinical-protocols/genus/consistency/{user_id}/streak")
    assert streak.status_code == 200
    assert streak.json()["current_streak"] == 2

    recommendations = client.get(f"/api/v3/clinical-protocols/genus/recommendations/{user_id}")
    assert recommendations.status_code == 200
    rec_data = recommendations.json()
    rec_types = {item["type"] for item in rec_data["recommendations"]}
    assert "build_streak" in rec_types
    assert "try_audiovisual" in rec_types
    assert "increase_duration" not in rec_types


def test_record_session_rejects_bad_date_without_poisoning(client: TestClient) -> None:
    # A non-ISO date must be rejected at record time (400) and must NOT be stored;
    # otherwise it would poison every later metrics read (which parses the stored
    # date with date.fromisoformat) into a permanent 500.
    bad = client.post(
        "/api/v3/clinical-protocols/genus/record-session",
        json={
            "session_id": "bad-date-session",
            "duration_minutes": 60,
            "completed": True,
            "modality": "audio_only",
            "date": "not-a-date",
        },
    )
    assert bad.status_code == 400
    # A subsequent metrics read still succeeds — the bad record was never stored.
    consistency = client.get("/api/v3/clinical-protocols/genus/consistency/whoever")
    assert consistency.status_code == 200
