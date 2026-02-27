# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from datetime import date

from fluctara.advancedai.engine import (
    AdvancedAIEngine,
    BiorhythmCalculator,
    CoachingStyle,
)


def test_biorhythm_calculate():
    bd = date(1990, 6, 15)
    state = BiorhythmCalculator.calculate(bd, date(2026, 2, 26))
    assert -1.0 <= state.physical <= 1.0
    assert -1.0 <= state.emotional <= 1.0
    assert -1.0 <= state.intellectual <= 1.0
    assert -1.0 <= state.intuitive <= 1.0
    assert isinstance(state.optimal_activities, list)


def test_biorhythm_forecast():
    bd = date(1990, 1, 1)
    fc = BiorhythmCalculator.forecast(bd, days_ahead=3)
    assert len(fc) == 3
    assert "date" in fc[0]
    assert "composite" in fc[0]


def test_set_and_get_biorhythm():
    eng = AdvancedAIEngine()
    assert eng.get_biorhythm("u1") is None
    eng.set_user_birth_date("u1", date(1985, 3, 20))
    state = eng.get_biorhythm("u1")
    assert state is not None
    assert -1.0 <= state.composite <= 1.0


def test_get_biorhythm_forecast():
    eng = AdvancedAIEngine()
    assert eng.get_biorhythm_forecast("u1") is None
    eng.set_user_birth_date("u1", date(1990, 1, 1))
    fc = eng.get_biorhythm_forecast("u1", 5)
    assert fc is not None
    assert len(fc) == 5


def test_get_recommendation():
    eng = AdvancedAIEngine()
    rec = eng.get_recommendation("u1")
    assert rec.recommended_goal
    assert rec.confidence >= 0.5
    assert len(rec.personalization_factors) >= 2


def test_get_recommendation_with_goals():
    eng = AdvancedAIEngine()
    rec = eng.get_recommendation("u1", goals=["sleep", "focus"])
    assert rec.recommended_goal in ("sleep", "focus")


def test_generate_protocol():
    eng = AdvancedAIEngine()
    proto = eng.generate_protocol("focus")
    assert proto.beat_frequency > 0
    assert proto.session_duration > 0
    assert proto.carrier_frequency > 0


def test_generate_protocol_adapts_to_stress():
    eng = AdvancedAIEngine()
    normal = eng.generate_protocol("focus")
    stressed = eng.generate_protocol(
        "focus",
        current_state={"stress_level": 9},
    )
    assert stressed.beat_frequency < normal.beat_frequency


def test_generate_protocol_beginner():
    eng = AdvancedAIEngine()
    proto = eng.generate_protocol(
        "meditation",
        user_profile={"experience_level": "beginner"},
    )
    assert any("beginner" in a for a in proto.adaptations)


def test_record_session_and_patterns():
    eng = AdvancedAIEngine()
    eng.record_session_outcome("u1", "focus", "focus", 0.8, 25)
    eng.record_session_outcome("u1", "focus", "focus", 0.9, 30)
    eng.record_session_outcome("u1", "sleep", "sleep", 0.7, 45)
    patterns = eng.get_user_patterns("u1")
    assert patterns["sessions"] == 3
    assert patterns["patterns"][0]["goal"] == "focus"


def test_user_patterns_empty():
    eng = AdvancedAIEngine()
    patterns = eng.get_user_patterns("u1")
    assert patterns["sessions"] == 0


def test_chat_stressed():
    eng = AdvancedAIEngine()
    resp = eng.chat("u1", "I'm feeling very stressed", CoachingStyle.ENCOURAGING)
    assert resp.mood_detected == "stressed"
    assert resp.style_used == "encouraging"
    assert len(resp.suggestions) >= 1


def test_chat_analytical():
    eng = AdvancedAIEngine()
    resp = eng.chat("u1", "I feel tired and exhausted", CoachingStyle.ANALYTICAL)
    assert resp.mood_detected == "tired"
    assert resp.style_used == "analytical"


def test_chat_neutral():
    eng = AdvancedAIEngine()
    resp = eng.chat("u1", "Hello", CoachingStyle.MEDITATIVE)
    assert resp.mood_detected == "neutral"
    assert resp.message


def test_all_coaching_styles():
    eng = AdvancedAIEngine()
    for style in CoachingStyle:
        resp = eng.chat("u1", "stressed and anxious", style)
        assert resp.style_used == style.value
