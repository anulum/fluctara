# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Therapy Suite

"""Unit tests of the therapy suite: text analysis, content, questionnaires, sessions, mood."""

from __future__ import annotations

import pytest

from fluctara.therapy.suite import (
    ContentGenerator,
    ConversationPhase,
    CrisisLevel,
    EmotionalAnalyzer,
    EmotionalState,
    InterventionRecommender,
    OutcomeScorer,
    TherapyFramework,
    TherapySuite,
)

# --- EmotionalAnalyzer ---


def test_analyzer_positive_text() -> None:
    """Positive words give a positive tone and valence."""
    analyzer = EmotionalAnalyzer()
    result = analyzer.analyze_text("I feel happy and grateful today")
    assert result["dominant_emotion"] == "positive"
    assert result["valence"] > 0
    assert result["crisis_indicated"] is False
    assert isinstance(result["distortions"], list)


def test_analyzer_negative_text() -> None:
    """Negative words give a negative tone and valence."""
    analyzer = EmotionalAnalyzer()
    result = analyzer.analyze_text("I feel sad and hopeless and worthless")
    assert result["dominant_emotion"] == "negative"
    assert result["valence"] < 0
    assert result["crisis_indicated"] is False


def test_analyzer_stressed_text() -> None:
    """Stress words give a stressed tone without a crisis."""
    analyzer = EmotionalAnalyzer()
    result = analyzer.analyze_text("I am so overwhelmed and stressed by everything")
    assert result["dominant_emotion"] == "stressed"
    assert result["arousal"] > 0


def test_analyzer_crisis_detection() -> None:
    """Self-harm language sets the crisis flag."""
    analyzer = EmotionalAnalyzer()
    result = analyzer.analyze_text("I want to end my life")
    assert result["crisis_indicated"] is True
    assert result["dominant_emotion"] == "crisis"


def test_analyzer_neutral_text() -> None:
    """Text without listed words is neutral."""
    analyzer = EmotionalAnalyzer()
    result = analyzer.analyze_text("The weather is moderate today")
    assert result["dominant_emotion"] == "neutral"
    assert result["valence"] == 0.0


def test_analyzer_empty_text() -> None:
    """Empty text is neutral with zero valence and arousal."""
    analyzer = EmotionalAnalyzer()
    result = analyzer.analyze_text("")
    assert result["dominant_emotion"] == "neutral"
    assert result["valence"] == 0.0
    assert result["arousal"] == 0.0
    assert result["crisis_indicated"] is False
    assert result["distortions"] == []


def test_analyzer_detects_cognitive_distortions() -> None:
    """A distortion cue phrase is reported."""
    analyzer = EmotionalAnalyzer()
    result = analyzer.analyze_text("I should always be perfect or nothing matters")
    assert len(result["distortions"]) > 0


# --- InterventionRecommender ---


def test_intervention_recommend_cbt() -> None:
    """CBT exercises are recommended for a neutral state."""
    engine = InterventionRecommender()
    results = engine.recommend("u1", EmotionalState.NEUTRAL, TherapyFramework.CBT)
    assert isinstance(results, list)
    assert len(results) > 0
    assert all(r["framework"] == TherapyFramework.CBT for r in results)


def test_intervention_recommend_low_state_filters() -> None:
    """A low state keeps only regulation exercises."""
    engine = InterventionRecommender()
    results = engine.recommend("u1", EmotionalState.LOW, TherapyFramework.DBT)
    assert isinstance(results, list)
    for r in results:
        assert r["category"] in ("distress_tolerance", "mindfulness", "behavioral")


def test_intervention_recommend_act() -> None:
    """ACT exercises are recommended for ACT."""
    engine = InterventionRecommender()
    results = engine.recommend("u1", EmotionalState.GOOD, TherapyFramework.ACT)
    assert isinstance(results, list)
    assert all(r["framework"] == TherapyFramework.ACT for r in results)


def test_intervention_recommend_max_four() -> None:
    """At most four exercises are recommended."""
    engine = InterventionRecommender()
    results = engine.recommend("u1", EmotionalState.NEUTRAL, TherapyFramework.CBT)
    assert len(results) <= 4


# --- ContentGenerator ---


def test_content_generate_affirmation_known_category() -> None:
    """A known category's affirmation is returned."""
    cg = ContentGenerator()
    result = cg.generate_affirmation("resilience")
    assert result["category"] == "resilience"
    assert isinstance(result["affirmation"], str)
    assert len(result["affirmation"]) > 0


def test_content_generate_affirmation_unknown_category_falls_back() -> None:
    """An unknown category falls back to self-worth."""
    cg = ContentGenerator()
    result = cg.generate_affirmation("nonexistent_category")
    assert result["category"] == "nonexistent_category"
    # Falls back to self_worth pool
    assert result["affirmation"] in [
        "I am enough exactly as I am.",
        "My value is not determined by my productivity.",
        "I deserve care and compassion.",
    ]


def test_content_generate_journaling_prompt() -> None:
    """A known category's journaling prompt is returned."""
    cg = ContentGenerator()
    result = cg.generate_journaling_prompt("self_compassion")
    assert result["category"] == "self_compassion"
    assert isinstance(result["prompt"], str)


def test_content_generate_journaling_prompt_unknown_falls_back() -> None:
    """An unknown category falls back to gratitude."""
    cg = ContentGenerator()
    result = cg.generate_journaling_prompt("unknown")
    assert result["category"] == "unknown"
    # Falls back to gratitude pool
    assert result["prompt"] in [
        "List three small things that went well today.",
        "Who helped you this week and how?",
        "What does your body allow you to do that you appreciate?",
    ]


def test_content_generate_meditation_script_known_theme() -> None:
    """A known theme's script embeds the duration."""
    cg = ContentGenerator()
    result = cg.generate_meditation_script("body_scan", 15)
    assert result["theme"] == "body_scan"
    assert result["duration_minutes"] == 15
    assert "15" in result["script"]


def test_content_generate_meditation_script_unknown_theme_falls_back() -> None:
    """An unknown theme falls back to breath."""
    cg = ContentGenerator()
    result = cg.generate_meditation_script("ocean_waves", 10)
    assert result["theme"] == "ocean_waves"
    # Falls back to breath script
    assert "breath" in result["script"].lower()


def test_content_generate_cognitive_reframe_known_distortions() -> None:
    """Known distortions get their reframe prompts."""
    cg = ContentGenerator()
    result = cg.generate_cognitive_reframe(
        "I'm a total failure",
        ["all_or_nothing", "catastrophizing"],
    )
    assert result["original_thought"] == "I'm a total failure"
    assert len(result["reframe_prompts"]) == 2
    assert "middle-ground" in result["reframe_prompts"][0]


def test_content_generate_cognitive_reframe_no_distortions() -> None:
    """Without distortions a general prompt is returned."""
    cg = ContentGenerator()
    result = cg.generate_cognitive_reframe("Something happened", [])
    assert result["distortions"] == []
    assert len(result["reframe_prompts"]) == 1
    assert "alternative" in result["reframe_prompts"][0].lower()


# --- OutcomeScorer ---


def test_outcome_get_assessment_phq9() -> None:
    """The PHQ-9 definition carries its items, range and bands."""
    os_sys = OutcomeScorer()
    assessment = os_sys.get_assessment("phq9")
    assert assessment["name"] == "PHQ-9"
    assert assessment["max"] == 27
    assert len(assessment["items"]) == 9
    assert assessment["bands"][3] == {
        "id": "moderately_severe",
        "label": "Moderately severe",
        "min": 15,
        "max": 19,
    }


def test_outcome_get_assessment_invalid_raises() -> None:
    """An unknown questionnaire raises KeyError."""
    os_sys = OutcomeScorer()
    with pytest.raises(KeyError):
        os_sys.get_assessment("nonexistent")


def test_outcome_score_assessment_severity_levels() -> None:
    """PHQ-9 totals fall in the published bands."""
    os_sys = OutcomeScorer()
    result = os_sys.score_assessment("phq9", [0, 0, 0, 1, 0, 0, 0, 0, 0], "u1")
    assert (result["score"], result["band"], result["severity"]) == (1, "minimal", "Minimal")

    result = os_sys.score_assessment("phq9", [2, 2, 2, 2, 2, 0, 0, 0, 0], "u1")
    assert (result["score"], result["severity"]) == (10, "Moderate")

    result = os_sys.score_assessment("phq9", [3, 3, 3, 3, 3, 0, 0, 0, 0], "u1")
    assert (result["score"], result["band"]) == (15, "moderately_severe")
    assert result["safety_flags"] == []
    assert "crisis_support" not in result


def test_outcome_score_assessment_invalid_measure_raises() -> None:
    """Scoring an unknown questionnaire raises KeyError."""
    os_sys = OutcomeScorer()
    with pytest.raises(KeyError):
        os_sys.score_assessment("bogus", [1, 2], "u1")


def test_outcome_progress_insufficient_data() -> None:
    """Fewer than two results give no trend."""
    os_sys = OutcomeScorer()
    progress = os_sys.get_progress("u1", "phq9")
    assert progress["trend"] == "insufficient_data"


def test_outcome_progress_improving() -> None:
    """A falling PHQ-9 total is improving."""
    os_sys = OutcomeScorer()
    # PHQ-9: lower is better, so declining total = improving
    os_sys.score_assessment("phq9", [3, 3, 3, 3, 3, 3, 3, 3, 3], "u1")  # 27
    os_sys.score_assessment("phq9", [1, 1, 1, 1, 1, 1, 1, 1, 1], "u1")  # 9
    progress = os_sys.get_progress("u1", "phq9")
    assert progress["trend"] == "improving"
    assert progress["delta"] == -18


def test_outcome_progress_declining() -> None:
    """A rising PHQ-9 total is declining."""
    os_sys = OutcomeScorer()
    # PHQ-9: lower is better, so rising total = declining
    os_sys.score_assessment("phq9", [0, 0, 0, 0, 0, 0, 0, 0, 0], "u1")  # 0
    os_sys.score_assessment("phq9", [3, 3, 3, 3, 3, 3, 3, 3, 3], "u1")  # 27
    progress = os_sys.get_progress("u1", "phq9")
    assert progress["trend"] == "declining"
    assert progress["delta"] == 27


def test_outcome_progress_wemwbs_higher_is_better() -> None:
    """Stored WEMWBS results trend upwards as improving when rescored."""
    os_sys = OutcomeScorer()
    # WEMWBS can no longer be scored (no licence); results stored before are still read,
    # rescored with higher totals meaning better wellbeing, and invalid ones are left out.
    records = [
        {"measure_id": "wemwbs", "responses": [1] * 14, "date": "2026-09-01T00:00:00+00:00"},
        {"measure_id": "wemwbs", "responses": [0] * 14, "date": "2026-09-02T00:00:00+00:00"},
        {"measure_id": "wemwbs", "responses": [4] * 14, "date": "2026-09-03T00:00:00+00:00"},
    ]
    os_sys._store("outcome", "u1", {"records": records}, user_id="u1")
    progress = os_sys.get_progress("u1", "wemwbs")
    assert progress["trend"] == "improving"
    assert progress["delta"] == 42
    assert progress["excluded_records"] == 1
    assert [e["band"] for e in progress["entries"]] == [None, None]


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


def test_engine_get_mood_summary_stale_entries_only() -> None:
    # A profile that exists but whose only mood entry falls outside the window
    # returns the empty summary (the "no recent entries" branch).
    """Entries older than the period give an empty summary."""
    eng = TherapySuite()
    eng.log_mood("u1", score=6, energy=6, anxiety=3, sleep_hours=7.0)
    # Backdate the stored entry through the store (memory mode returns the
    # live mapping) so the only entry falls outside the 7-day window.
    profile = eng._load("profile", "u1")
    assert profile is not None
    profile["mood_entries"][0]["timestamp"] = "2000-01-01T00:00:00+00:00"
    summary = eng.get_mood_summary("u1", days=7)
    assert summary["entries"] == 0


def test_engine_get_profile_creates_default() -> None:
    """Reading a profile creates the empty one."""
    eng = TherapySuite()
    profile = eng.get_profile("new_user")
    assert profile["user_id"] == "new_user"
    assert profile["preferred_framework"] == TherapyFramework.CBT
    assert profile["session_count"] == 0


def test_engine_update_profile() -> None:
    """Known profile fields are replaced."""
    eng = TherapySuite()
    eng.get_profile("u1")
    updated = eng.update_profile(
        "u1",
        {
            "preferred_framework": TherapyFramework.ACT,
            "goals": ["reduce anxiety", "improve sleep"],
        },
    )
    assert updated["preferred_framework"] == TherapyFramework.ACT
    assert updated["goals"] == ["reduce anxiety", "improve sleep"]


def test_engine_update_profile_ignores_unknown_fields() -> None:
    """Unknown profile fields are ignored."""
    eng = TherapySuite()
    updated = eng.update_profile("u1", {"nonexistent_field": "value"})
    assert "nonexistent_field" not in updated


def test_engine_log_mood_and_retrieve() -> None:
    """A logged mood entry is read back."""
    eng = TherapySuite()
    entry = eng.log_mood("u1", score=8, energy=7, anxiety=2, sleep_hours=7.5)
    assert entry["score"] == 8
    assert entry["energy"] == 7
    assert entry["anxiety"] == 2
    assert entry["sleep_hours"] == 7.5
    entries = eng.get_mood_entries("u1")
    assert len(entries) == 1
    assert entries[0]["score"] == 8


def test_engine_log_mood_clamps_values() -> None:
    """Mood scores are clamped to 1-10."""
    eng = TherapySuite()
    entry = eng.log_mood("u1", score=99, energy=0, anxiety=-5, sleep_hours=6.0)
    assert entry["score"] == 10
    assert entry["energy"] == 1
    assert entry["anxiety"] == 1


def test_engine_get_mood_entries_empty() -> None:
    """An account without a profile has no mood entries."""
    eng = TherapySuite()
    entries = eng.get_mood_entries("no_such_user")
    assert entries == []


def test_engine_get_mood_entries_limit() -> None:
    """Only the latest entries up to the limit are returned."""
    eng = TherapySuite()
    for i in range(10):
        eng.log_mood("u1", score=i + 1, energy=5, anxiety=5, sleep_hours=7.0)
    entries = eng.get_mood_entries("u1", limit=3)
    assert len(entries) == 3
    # Should return the last 3 entries
    assert entries[0]["score"] == 8
    assert entries[2]["score"] == 10


def test_engine_get_mood_summary() -> None:
    """The summary averages recent entries."""
    eng = TherapySuite()
    eng.log_mood("u1", score=6, energy=5, anxiety=4, sleep_hours=7.0)
    eng.log_mood("u1", score=8, energy=7, anxiety=2, sleep_hours=8.0)
    summary = eng.get_mood_summary("u1", days=7)
    assert summary["entries"] == 2
    assert summary["avg_score"] == 7.0
    assert summary["avg_energy"] == 6.0
    assert summary["avg_anxiety"] == 3.0
    assert summary["avg_sleep_hours"] == 7.5


def test_engine_get_mood_summary_no_user() -> None:
    """An account without a profile has an empty summary."""
    eng = TherapySuite()
    summary = eng.get_mood_summary("ghost_user", days=7)
    assert summary["entries"] == 0
    assert "avg_score" not in summary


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
