# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Therapy Extended

from __future__ import annotations

from fluctara.therapy.engine import (
    ContentGenerator,
    EmotionalAnalyzer,
    OutcomeSystem,
    TherapyEngine,
)


def test_emotional_analyzer():
    analyzer = EmotionalAnalyzer()
    result = analyzer.analyze_text("I feel very anxious and stressed today")
    assert isinstance(result, dict)


def test_emotional_analyzer_positive():
    analyzer = EmotionalAnalyzer()
    result = analyzer.analyze_text("I feel happy and grateful and joyful")
    assert isinstance(result, dict)


def test_content_generator_affirmation():
    cg = ContentGenerator()
    result = cg.generate_affirmation("general")
    assert isinstance(result, dict)


def test_content_generator_meditation():
    cg = ContentGenerator()
    result = cg.generate_meditation_script("calm", 10)
    assert isinstance(result, dict)


def test_outcome_system_get():
    os_sys = OutcomeSystem()
    assessment = os_sys.get_assessment("phq9")
    assert isinstance(assessment, dict)


def test_outcome_system_score():
    os_sys = OutcomeSystem()
    result = os_sys.score_assessment("phq9", [2, 1, 3, 0, 1, 2, 1, 0, 1], "u1")
    assert isinstance(result, dict)


def test_therapy_engine_session():
    eng = TherapyEngine()
    session = eng.start_session("u1", "cbt")
    assert session is not None
    assert hasattr(session, "session_id") or isinstance(session, dict)


def test_therapy_engine_process():
    eng = TherapyEngine()
    session = eng.start_session("u1", "act")
    sid = session["id"]
    response = eng.process_message(sid, "I feel overwhelmed", "u1")
    assert response is not None


def test_therapy_engine_mood():
    eng = TherapyEngine()
    eng.log_mood("u1", score=7, energy=6, anxiety=3, sleep_hours=7.5)
    entries = eng.get_mood_entries("u1")
    assert len(entries) >= 1


def test_therapy_engine_end():
    eng = TherapyEngine()
    session = eng.start_session("u1", "dbt")
    sid = session["id"]
    result = eng.end_session(sid, "u1")
    assert result is not None
