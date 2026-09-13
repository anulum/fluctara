# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Protocols Compatibility Tests
"""Focused coverage for standalone-compatible clinical protocols routes."""

from __future__ import annotations

import struct
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi.testclient import TestClient

_SAMPLE_RATE = 44_100


def _assert_streamed_wav(response: Any, filename: str, minutes: int) -> None:
    """Check headers, declared length and RIFF format of a streamed WAV response."""
    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    assert f"filename={filename}" in response.headers["content-disposition"]
    expected = 44 + minutes * 60 * _SAMPLE_RATE * 4
    assert int(response.headers["content-length"]) == expected
    body = response.content
    assert len(body) == expected
    assert body[:4] == b"RIFF" and body[8:16] == b"WAVEfmt "
    channels, rate = struct.unpack("<HI", body[22:28])
    assert (channels, rate) == (2, _SAMPLE_RATE)


def test_clinical_protocol_status_lists_the_catalogue(client: TestClient) -> None:
    """The status route reports phase 36 and its protocol identifiers."""
    status = client.get("/api/v3/clinical-protocols/status")
    assert status.status_code == 200
    status_data = status.json()
    assert status_data["available"] is True
    assert status_data["status"]["phase"] == 36
    assert "gamma_40hz" in status_data["status"]["protocols"]


def test_gamma_route_streams_a_full_length_stereo_wav(client: TestClient) -> None:
    """The shortest admitted gamma request streams five minutes at 44.1 kHz."""
    gamma = client.post(
        "/api/v3/clinical-protocols/gamma",
        json={
            "duration_minutes": 5,
            "frequency": 40.0,
            "modulation_type": "continuous",
            "include_visual_cue": False,
        },
    )
    _assert_streamed_wav(gamma, "gamma_40.0hz_5.0min.wav", 5)


def test_vagus_route_streams_a_full_length_wav(client: TestClient) -> None:
    """The shortest admitted vagus request streams five minutes at 44.1 kHz."""
    vagus = client.post(
        "/api/v3/clinical-protocols/vagus",
        json={"duration_minutes": 5, "protocol": "anti_stress", "intensity": "moderate"},
    )
    _assert_streamed_wav(vagus, "vagus_anti_stress_5.0min.wav", 5)


def test_hrv_coherence_route_streams_a_full_length_wav(client: TestClient) -> None:
    """The shortest admitted HRV request streams five minutes at 44.1 kHz."""
    hrv = client.post(
        "/api/v3/clinical-protocols/hrv-coherence",
        json={"duration_minutes": 5, "breathing_rate": 6.0, "target_coherence": 0.8},
    )
    _assert_streamed_wav(hrv, "hrv_coherence_6.0bpm_5.0min.wav", 5)


def test_tinnitus_route_streams_a_full_length_wav(client: TestClient) -> None:
    """The shortest admitted tinnitus request streams ten minutes at 44.1 kHz."""
    tinnitus = client.post(
        "/api/v3/clinical-protocols/tinnitus",
        json={"duration_minutes": 10, "tinnitus_frequency": 6000, "protocol_type": "masking"},
    )
    _assert_streamed_wav(tinnitus, "tinnitus_masking_10.0min.wav", 10)


def test_render_route_refuses_a_duration_beyond_its_limit(client: TestClient) -> None:
    """Request validation stops an over-long render before any audio is produced."""
    response = client.post(
        "/api/v3/clinical-protocols/gamma",
        json={"duration_minutes": 61, "frequency": 40.0, "modulation_type": "pulsed"},
    )
    assert response.status_code == 422


def test_genus_prevention_routes_assess_reject_and_start(client: TestClient) -> None:
    """Prevention info, assessment, refusal of an ineligible start and an eligible start."""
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
    """Recorded sessions drive the streak, metrics and recommendations routes."""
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
    """A malformed session date is refused and never breaks later metrics reads."""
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
