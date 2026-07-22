# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — AI Voice Compatibility Tests
"""Focused coverage for standalone-compatible AI voice routes."""

from __future__ import annotations

import numpy as np
import pytest
from fastapi.testclient import TestClient

from fluctara.voiceai.compat import AIVoiceCompatService, get_ai_voice_compat_service


def test_service_owner_none_uses_the_plain_key() -> None:
    """The R61 opt-in: a direct caller with owner=None keeps the legacy plain
    twin key, so existing non-route callers are byte-unchanged."""
    svc = AIVoiceCompatService()
    twin_id = svc.create_twin({"user_id": "legacy", "stress": 0.8})
    assert twin_id == "legacy"
    assert "legacy" in svc._profiles  # plain key, not owner-scoped
    assert svc._profiles["legacy"].owner is None
    rec = svc.recommend("legacy", {"goal": "relaxation"})
    assert "protocol" in rec


def test_service_owner_scoping_isolates_the_same_twin_id() -> None:
    """Two owners can hold the same client twin_id without colliding, and one
    owner's recommend auto-creates only within their own namespace."""
    svc = AIVoiceCompatService()
    svc.create_twin({"user_id": "dup", "stress": 0.9}, owner="alice")
    # bob recommends the same id cold — auto-creates his own, leaves alice's.
    svc.recommend("dup", {"goal": "focus"}, owner="bob")
    owners = sorted(
        p.owner for p in svc._profiles.values() if p.twin_id == "dup" and p.owner is not None
    )
    assert owners == ["alice", "bob"]


def test_ai_voice_status_and_analysis_routes(client: TestClient) -> None:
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


def test_ai_voice_soundscape_route_returns_wav(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_ai_voice_compat_service(), "_sample_rate", 200)

    response = client.post(
        "/api/v3/ai-voice/generative-soundscape",
        json={
            "duration_minutes": 5,
            "style": "ambient",
            "mood": "calm",
            "evolution_rate": 0.4,
        },
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "audio/wav"
    assert "filename=generative_ambient_calm_5.0min.wav" in response.headers["content-disposition"]
    assert len(response.content) > 44


def test_ai_voice_digital_twin_routes_create_and_recommend(client: TestClient) -> None:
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
