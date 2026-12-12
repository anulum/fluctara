# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — AI Voice Compatibility Tests
"""Focused coverage for standalone-compatible AI voice routes.

The generative soundscape passes real admission, the render queue and sealed custody
(``render_client``).
"""

from __future__ import annotations

import struct
from collections.abc import Callable

import numpy as np
import pytest
from fastapi.testclient import TestClient

from fluctara.voiceai.compat import AIVoiceCompatService

_SOUNDSCAPE = "/api/v3/ai-voice/generative-soundscape"


def test_service_owner_none_uses_the_plain_key() -> None:
    """A direct caller with ``owner=None`` keeps the legacy plain twin key.

    Existing non-route callers are therefore byte-unchanged.
    """
    svc = AIVoiceCompatService()
    twin_id = svc.create_twin({"user_id": "legacy", "stress": 0.8})
    assert twin_id == "legacy"
    assert "legacy" in svc._profiles  # plain key, not owner-scoped
    assert svc._profiles["legacy"].owner is None
    rec = svc.recommend("legacy", {"goal": "relaxation"})
    assert "protocol" in rec


def test_service_owner_scoping_isolates_the_same_twin_id() -> None:
    """Two owners can hold the same client twin id without colliding.

    One owner's recommendation auto-creates a twin only within their own namespace.
    """
    svc = AIVoiceCompatService()
    svc.create_twin({"user_id": "dup", "stress": 0.9}, owner="alice")
    # bob recommends the same id cold — auto-creates his own, leaves alice's.
    svc.recommend("dup", {"goal": "focus"}, owner="bob")
    owners = sorted(
        p.owner for p in svc._profiles.values() if p.twin_id == "dup" and p.owner is not None
    )
    assert owners == ["alice", "bob"]


def test_ai_voice_status_and_analysis_routes(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """Status reports phase 37 and a float32 recording is analysed into bounded indicators."""
    grant_biometrics("test_user")
    status = client.get("/api/v3/ai-voice/status")
    assert status.status_code == 200
    status_data = status.json()
    assert status_data["available"] is True
    assert status_data["status"]["phase"] == 37
    assert status_data["status"]["components"]["voice_biomarkers"] is True

    t = np.linspace(0.0, 1.0, 16_000, dtype=np.float32)
    audio = (0.3 * np.sin(2 * np.pi * 180.0 * t)).astype(np.float32).tobytes()
    analysis = client.post(
        "/api/v3/ai-voice/analyze-voice?analysis_type=stress",
        content=audio,
        headers={"content-type": "application/octet-stream"},
    )
    assert analysis.status_code == 200
    data = analysis.json()
    assert data["detected_mood"] in {
        "neutral",
        "anxious",
        "depressed",
        "stressed",
        "calm",
        "energized",
        "fatigued",
    }
    assert 0.0 <= data["stress_indicator"] <= 1.0
    assert 0.0 <= data["confidence"] <= 1.0
    assert "pitch_mean" in data["features"]
    assert len(data["recommendations"]) >= 1


def test_soundscape_is_rendered_through_the_queue(render_client: TestClient) -> None:
    """A five-minute render returns a 2 kHz stereo WAV of the declared length."""
    response = render_client.post(
        _SOUNDSCAPE,
        json={"duration_minutes": 5, "style": "generative", "mood": "focus"},
        headers={"Idempotency-Key": "soundscape-generative"},
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "audio/wav"
    assert response.headers["x-fluctara-operation-id"]
    disposition = response.headers["content-disposition"]
    assert "filename=generative_generative_focus_5.0min.wav" in disposition
    body = response.content
    assert len(body) == 44 + 600_000 * 4 == int(response.headers["content-length"])
    assert struct.unpack("<HHIIHH", body[20:36]) == (1, 2, 2_000, 8_000, 4, 16)
    samples = np.frombuffer(body[44:], dtype="<i2").reshape(-1, 2)
    assert np.array_equal(samples[:, 0], samples[:, 1])


def test_soundscape_requires_an_idempotency_key_and_valid_parameters(
    render_client: TestClient,
) -> None:
    """A missing key is 428; durations outside 5-60 minutes or unknown styles are 422."""
    assert render_client.post(_SOUNDSCAPE, json={"duration_minutes": 5}).status_code == 428
    headers = {"Idempotency-Key": "soundscape-invalid"}
    for body in (
        {"duration_minutes": 4.9},
        {"duration_minutes": 60.1},
        {"style": "urban"},
        {"mood": "angry"},
        {"evolution_rate": 0.0},
    ):
        assert render_client.post(_SOUNDSCAPE, json=body, headers=headers).status_code == 422


def test_ai_voice_digital_twin_routes_create_and_recommend(
    client: TestClient, grant_biometrics: Callable[[str], None]
) -> None:
    """A created twin is recommended the relaxation protocol for a stressed relaxation goal."""
    grant_biometrics("test_user")
    created = client.post(
        "/api/v3/ai-voice/digital-twin/create",
        json={
            "user_id": "voice_twin_123",
            "profile_type": "wellness",
            "goal": "relaxation",
            "stress": 0.82,
            "energy": 0.28,
        },
    )
    assert created.status_code == 200
    assert created.json() == {"twin_id": "voice_twin_123", "status": "created"}

    recommendation = client.post(
        "/api/v3/ai-voice/digital-twin/voice_twin_123/recommend",
        json={"current_state": "stressed", "goal": "relaxation"},
    )
    assert recommendation.status_code == 200
    data = recommendation.json()
    assert data["protocol"] == "binaural_relaxation"
    assert 0.0 <= data["confidence"] <= 1.0
    assert "carrier_frequency" in data["parameters"]
    assert "beat_frequency" in data["parameters"]
    assert "calm induction" in data["reasoning"] or "stabilisation" in data["reasoning"]


def test_voice_service_handles_pcm_edge_cases_and_biomarker_modes() -> None:
    """Empty and one-byte bodies decode to nothing; PCM is analysed for every focus."""
    service = AIVoiceCompatService()
    assert service._decode_audio(b"").size == 0
    assert service._decode_audio(b"x").size == 0

    pcm = (np.arange(257, dtype=np.int16) - 128).tobytes()
    for analysis_type in (
        "mood",
        "fatigue",
        "depression_indicators",
        "anxiety_indicators",
    ):
        result = service.analyze_voice(pcm, analysis_type)
        assert result["detected_mood"]
        assert 0.0 <= result["confidence"] <= 1.0


@pytest.mark.parametrize(
    ("profile", "context", "expected"),
    [
        (
            {"user_id": "focus", "stress": 0.2, "energy": 0.8, "focus": 0.2},
            {"goal": "focus", "current_state": {"mood": "fatigued"}},
            {"binaural_focus", "gamma_40hz"},
        ),
        (
            {"user_id": "sleep", "stress": 0.9, "energy": 0.2},
            {
                "goal": "sleep",
                "current_state": "anxious",
                "available_protocols": ["theta_meditation", "sleep_delta"],
            },
            {"theta_meditation", "sleep_delta"},
        ),
        (
            {"user_id": "energy", "energy": "invalid", "focus": None},
            {
                "goal": "energy activation",
                "current_state": None,
                "available_protocols": ["energy_beta", "neutral"],
            },
            {"energy_beta"},
        ),
    ],
)
def test_twin_recommendation_covers_goal_and_state_scoring(
    profile: dict[str, object],
    context: dict[str, object],
    expected: set[str],
) -> None:
    """Goals, moods and twin state steer the recommended protocol."""
    service = AIVoiceCompatService()
    twin_id = service.create_twin(profile)
    result = service.recommend(twin_id, context)
    assert result["protocol"] in expected
    assert result["reasoning"]


@pytest.mark.parametrize(
    ("raw", "stress", "energy", "anxiety", "depression", "expected"),
    [
        ("neutral", 0.1, 0.2, 0.1, 0.8, "depressed"),
        ("neutral", 0.1, 0.5, 0.8, 0.1, "anxious"),
        ("neutral", 0.8, 0.5, 0.1, 0.1, "stressed"),
        ("neutral", 0.3, 0.2, 0.1, 0.1, "fatigued"),
        ("neutral", 0.1, 0.8, 0.1, 0.1, "energized"),
        ("relaxed", 0.1, 0.5, 0.1, 0.1, "calm"),
        ("unknown", 0.4, 0.5, 0.4, 0.1, "neutral"),
    ],
)
def test_mood_detection_prioritizes_biomarker_thresholds(
    raw: str,
    stress: float,
    energy: float,
    anxiety: float,
    depression: float,
    expected: str,
) -> None:
    """Depression, anxiety, stress, fatigue and energy thresholds win in that order."""
    service = AIVoiceCompatService()
    assert service._detect_mood(raw, stress, energy, anxiety, depression) == expected


def test_recommendation_helpers_cover_protocol_parameter_fallbacks() -> None:
    """Balanced biomarkers get the neutral advice; carriers and beats follow the protocol."""
    service = AIVoiceCompatService()
    recommendations = service._recommendations(
        "mood", "neutral", stress=0.1, energy=0.5, depression=0.1, anxiety=0.1
    )
    assert recommendations == [
        "Current biomarkers are balanced; maintain a neutral adaptive profile."
    ]

    assert service._recommendations(
        "mood", "calm", stress=0.8, energy=0.5, depression=0.1, anxiety=0.7
    ) == [
        "Reduce stimulation complexity and favour slow-evolving textures.",
        "Prefer predictable cadence over highly chaotic generative motion.",
    ]
    energising_beta = service._score_protocol("beta_boost", "energy activation", {}, {})
    assert energising_beta == pytest.approx(0.24)

    assert service._carrier_for_protocol("gamma_40hz", {}) == 220.0
    assert service._carrier_for_protocol("neutral", {"mood": "fatigued"}) == 196.0
    assert service._beat_for_protocol("gamma_40hz", "focus", {}) == 40.0
    assert service._beat_for_protocol("sleep_delta", "sleep", {}) == 2.5
    assert service._beat_for_protocol("neutral", "balance", {"stress_level": 0.8}) == 7.0
    assert service._beat_for_protocol("neutral", "balance", {}) == 10.0
