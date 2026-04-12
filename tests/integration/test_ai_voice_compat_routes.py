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

from fluctara.voiceai.compat import get_ai_voice_compat_service


def test_ai_voice_status_and_analysis_routes(client):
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


def test_ai_voice_soundscape_route_returns_wav(client, monkeypatch):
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


def test_ai_voice_digital_twin_routes_create_and_recommend(client):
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
