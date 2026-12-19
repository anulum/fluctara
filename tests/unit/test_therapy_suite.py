# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Therapy sessions and subsystem access
"""Exercise therapy sessions and subsystem access through the public interface."""

from __future__ import annotations

import pytest

from fluctara.therapy.suite import (
    ContentGenerator,
    ConversationPhase,
    CrisisLevel,
    EmotionalAnalyzer,
    InterventionRecommender,
    OutcomeScorer,
    TherapyFramework,
    TherapySuite,
)

# --- TherapySuite ---


def test_engine_start_session() -> None:
    """Starting a session greets the user in the chosen framework."""
    eng = TherapySuite()
    session = eng.start_session("u1", TherapyFramework.CBT)
    assert isinstance(session, dict)
    assert session["user_id"] == "u1"
    assert session["framework"] == TherapyFramework.CBT
    assert session["phase"] == ConversationPhase.GREETING
    assert session["ended_at"] is None
    assert len(session["messages"]) == 1
    assert "CBT" in session["messages"][0]["content"]


def test_engine_process_message_advances_phase() -> None:
    """Each message advances the session phase."""
    eng = TherapySuite()
    session = eng.start_session("u1", TherapyFramework.ACT)
    sid = session["id"]
    result = eng.process_message(sid, "I am doing fine today", "u1")
    assert result["session_phase"] == ConversationPhase.CHECK_IN
    result2 = eng.process_message(sid, "Just thinking about my week", "u1")
    assert result2["session_phase"] == ConversationPhase.EXPLORATION


def test_engine_process_message_crisis() -> None:
    """Self-harm language is answered with crisis contacts."""
    eng = TherapySuite()
    session = eng.start_session("u1", TherapyFramework.CBT)
    sid = session["id"]
    result = eng.process_message(sid, "I want to end my life", "u1", "CH")
    assert result["crisis_level"] == CrisisLevel.HIGH
    assert result["analysis"]["crisis_indicated"] is True
    assert "143" in result["response"]["content"]
    assert "144 or 112" in result["response"]["content"]
    assert result["crisis_support"]["region"] == "CH"
    calm = eng.process_message(sid, "I feel fine today", "u1")
    assert "crisis_support" not in calm


def test_engine_process_message_negative_recommends_intervention() -> None:
    """A negative message gets an exercise suggestion."""
    eng = TherapySuite()
    session = eng.start_session("u1", TherapyFramework.DBT)
    sid = session["id"]
    result = eng.process_message(sid, "I feel sad and hopeless and miserable", "u1")
    assert result["analysis"]["dominant_emotion"] == "negative"
    assert "response" in result


def test_engine_process_message_invalid_session_raises() -> None:
    """A message to a missing session raises KeyError."""
    eng = TherapySuite()
    with pytest.raises(KeyError):
        eng.process_message("nonexistent_session", "hello", "u1")


def test_engine_process_message_foreign_session_raises() -> None:
    # A session owned by another account is indistinguishable from missing.
    """A message to another account's session raises KeyError."""
    eng = TherapySuite()
    sid = eng.start_session("owner", TherapyFramework.CBT)["id"]
    with pytest.raises(KeyError):
        eng.process_message(sid, "hello", "intruder")


def test_engine_end_session() -> None:
    """Ending a session records its end and closing phase."""
    eng = TherapySuite()
    session = eng.start_session("u1", TherapyFramework.DBT)
    sid = session["id"]
    ended = eng.end_session(sid, "u1")
    assert ended["ended_at"] is not None
    assert ended["phase"] == ConversationPhase.CLOSING


def test_engine_end_session_invalid_raises() -> None:
    """Ending a missing session raises KeyError."""
    eng = TherapySuite()
    with pytest.raises(KeyError):
        eng.end_session("no_such_session", "u1")


def test_engine_end_session_foreign_raises() -> None:
    """Ending another account's session raises KeyError."""
    eng = TherapySuite()
    sid = eng.start_session("owner", TherapyFramework.DBT)["id"]
    with pytest.raises(KeyError):
        eng.end_session(sid, "intruder")


def test_engine_get_session() -> None:
    """The owner reads its session."""
    eng = TherapySuite()
    session = eng.start_session("u1", TherapyFramework.MI)
    sid = session["id"]
    retrieved = eng.get_session(sid, "u1")
    assert retrieved["id"] == sid
    assert retrieved["user_id"] == "u1"


def test_engine_get_session_foreign_raises() -> None:
    """Reading another account's session raises KeyError."""
    eng = TherapySuite()
    sid = eng.start_session("owner", TherapyFramework.MI)["id"]
    with pytest.raises(KeyError):
        eng.get_session(sid, "intruder")


def test_engine_process_message_negative_without_matching_exercise() -> None:
    # ACT-framework sessions have no low-state exercises (only "acceptance"),
    # so a negative message produces a response but records no intervention —
    # the empty-recommendation branch.
    """A negative message without a matching exercise still gets a reply."""
    eng = TherapySuite()
    sid = eng.start_session("u1", TherapyFramework.ACT)["id"]
    result = eng.process_message(sid, "I feel sad and hopeless and miserable", "u1")
    assert result["analysis"]["dominant_emotion"] == "negative"
    assert eng.get_session(sid, "u1")["interventions_used"] == []


def test_engine_session_increments_profile_count() -> None:
    """Each session increments the profile's session count."""
    eng = TherapySuite()
    eng.start_session("u1", TherapyFramework.CBT)
    eng.start_session("u1", TherapyFramework.ACT)
    profile = eng.get_profile("u1")
    assert profile["session_count"] == 2


def test_engine_delegates_to_subsystems() -> None:
    """The suite exposes its analyzer, recommender, content and scorer."""
    eng = TherapySuite()
    assert isinstance(eng.analyzer, EmotionalAnalyzer)
    assert isinstance(eng.interventions, InterventionRecommender)
    assert isinstance(eng.content, ContentGenerator)
    assert isinstance(eng.outcomes, OutcomeScorer)


def test_session_and_mood_share_only_the_owners_profile() -> None:
    """Starting sessions preserves mood history within one account and store."""
    from fluctara.therapy import TherapySuite as PublicSuite

    suite = PublicSuite()
    suite.log_mood("owner", score=6, energy=5, anxiety=4, sleep_hours=7.0)
    suite.start_session("owner", TherapyFramework.CBT)
    suite.start_session("other", TherapyFramework.ACT)
    suite.start_session("owner", TherapyFramework.ACT)

    assert suite.get_profile("owner")["session_count"] == 2
    assert suite.get_mood_summary("owner")["avg_score"] == 6
    assert suite.get_profile("other")["session_count"] == 1
    assert suite.get_mood_entries("other") == []
    independent = TherapySuite()
    assert independent.get_profile("owner")["session_count"] == 0
    assert independent.get_mood_entries("owner") == []
