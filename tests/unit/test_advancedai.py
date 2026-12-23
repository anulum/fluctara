# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Advancedai

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, date, datetime

import pytest

import fluctara.advancedai.suite as advancedai_module
from fluctara.advancedai.suite import (
    _COACH_RESPONSES,
    AdaptiveProtocolGenerator,
    AdvancedAISuite,
    BiorhythmCalculator,
    BiorhythmState,
    CoachingStyle,
    SessionRecommender,
    _numeric_hint,
    _optimal_activities,
    _ultradian_score,
    erase_user_data,
    get_suite,
)
from tests.account_clock import server_zone_on_another_day
from tests.unit._perf_budget import perf_budget


def test_biorhythm_calculate() -> None:
    bd = date(1990, 6, 15)
    target = date(2026, 2, 26)
    state = BiorhythmCalculator.calculate(bd, target)
    assert -1.0 <= state.physical <= 1.0
    assert -1.0 <= state.emotional <= 1.0
    assert -1.0 <= state.intellectual <= 1.0
    assert -1.0 <= state.intuitive <= 1.0
    assert isinstance(state.optimal_activities, list)
    # Critical days must be anchored on target_date, never silently on date.today().
    assert state.critical_days
    for iso_day in state.critical_days:
        parsed = date.fromisoformat(iso_day)
        assert 0 <= (parsed - target).days < 7
    # Near date.max must stop cleanly at date.max without ordinal overflow.
    edge = BiorhythmCalculator.calculate(bd, date.max)
    assert -1.0 <= edge.composite <= 1.0


def test_biorhythm_forecast() -> None:
    bd = date(1990, 1, 1)
    before = datetime.now(UTC)
    with server_zone_on_another_day(before):
        fc = BiorhythmCalculator.forecast(bd, days_ahead=3)
        state = BiorhythmCalculator.calculate(bd)
    assert len(fc) == 3
    # Without an account the first day is the UTC day, not the day of the server's zone.
    days = [before.date(), datetime.now(UTC).date()]
    assert date.fromisoformat(fc[0]["date"]) in days
    assert state in [BiorhythmCalculator.calculate(bd, day) for day in days]
    assert "date" in fc[0]
    assert "composite" in fc[0]
    for bad_days in (0, -3, 366):
        with pytest.raises(ValueError, match="days_ahead must be between 1 and 365"):
            BiorhythmCalculator.forecast(bd, days_ahead=bad_days)


def test_set_and_get_biorhythm() -> None:
    eng = AdvancedAISuite()
    assert eng.get_biorhythm("u1") is None
    eng.set_user_birth_date("u1", date(1985, 3, 20))
    state = eng.get_biorhythm("u1")
    assert state is not None
    assert -1.0 <= state.composite <= 1.0


def test_get_biorhythm_forecast() -> None:
    eng = AdvancedAISuite()
    assert eng.get_biorhythm_forecast("u1") is None
    eng.set_user_birth_date("u1", date(1990, 1, 1))
    fc = eng.get_biorhythm_forecast("u1", 5)
    assert fc is not None
    assert len(fc) == 5


def test_get_recommendation() -> None:
    eng = AdvancedAISuite()
    rec = eng.get_recommendation("u1")
    assert rec.recommended_goal
    # No ratings recorded: no effectiveness, and no calibrated confidence exists at all.
    assert rec.predicted_effectiveness is None
    assert rec.confidence is None
    assert rec.effectiveness_basis == "none"
    assert rec.recorded_ratings == 0
    assert rec.heuristic_score > 0.0
    assert len(rec.personalization_factors) >= 2


def test_get_recommendation_with_goals() -> None:
    eng = AdvancedAISuite()
    rec = eng.get_recommendation("u1", goals=["sleep", "focus"])
    assert rec.recommended_goal in ("sleep", "focus")


def test_generate_protocol() -> None:
    eng = AdvancedAISuite()
    proto = eng.generate_protocol("focus")
    assert proto.beat_frequency > 0
    assert proto.session_duration > 0
    assert proto.carrier_frequency > 0


def test_generate_protocol_adapts_to_stress() -> None:
    eng = AdvancedAISuite()
    normal = eng.generate_protocol("focus")
    stressed = eng.generate_protocol(
        "focus",
        current_state={"stress_level": 9},
    )
    assert stressed.beat_frequency < normal.beat_frequency


def test_generate_protocol_beginner() -> None:
    eng = AdvancedAISuite()
    proto = eng.generate_protocol(
        "meditation",
        user_profile={"experience_level": "beginner"},
    )
    assert any("beginner" in a for a in proto.adaptations)


def test_record_session_and_patterns() -> None:
    eng = AdvancedAISuite()
    eng.record_session_outcome("u1", "focus", "focus", 0.8, 25)
    eng.record_session_outcome("u1", "focus", "focus", 0.9, 30)
    eng.record_session_outcome("u1", "sleep", "sleep", 0.7, 45)
    patterns = eng.get_user_patterns("u1")
    assert patterns["sessions"] == 3
    assert patterns["patterns"][0]["goal"] == "focus"


def test_user_patterns_empty() -> None:
    eng = AdvancedAISuite()
    patterns = eng.get_user_patterns("u1")
    assert patterns["sessions"] == 0


def test_chat_stressed() -> None:
    eng = AdvancedAISuite()
    resp = eng.chat("u1", "I'm feeling very stressed", CoachingStyle.ENCOURAGING)
    assert resp.mood_detected == "stressed"
    assert resp.style_used == "encouraging"
    assert len(resp.suggestions) >= 1


def test_chat_analytical() -> None:
    eng = AdvancedAISuite()
    resp = eng.chat("u1", "I feel tired and exhausted", CoachingStyle.ANALYTICAL)
    assert resp.mood_detected == "tired"
    assert resp.style_used == "analytical"


def test_chat_neutral() -> None:
    eng = AdvancedAISuite()
    resp = eng.chat("u1", "Hello", CoachingStyle.MEDITATIVE)
    assert resp.mood_detected == "neutral"
    assert resp.message


def test_all_coaching_styles() -> None:
    eng = AdvancedAISuite()
    for style in CoachingStyle:
        resp = eng.chat("u1", "stressed and anxious", style)
        assert resp.style_used == style.value


class TestAdvancedAI:
    """Generator adaptations, user patterns, the singleton and coaching moods."""

    def test_biorhythm_no_birthdate(self) -> None:
        assert AdvancedAISuite().get_biorhythm("u1") is None

    def test_biorhythm_forecast_no_birthdate(self) -> None:
        assert AdvancedAISuite().get_biorhythm_forecast("u1") is None

    def test_generate_protocol_high_stress(self) -> None:
        result = AdaptiveProtocolGenerator().generate("focus", current_state={"stress_level": 9})
        assert result.beat_frequency < 14.0

    def test_generate_protocol_high_fatigue(self) -> None:
        result = AdaptiveProtocolGenerator().generate("focus", current_state={"fatigue_level": 9})
        assert result.session_duration > 25

    def test_generate_protocol_beginner(self) -> None:
        result = AdaptiveProtocolGenerator().generate(
            "focus", user_profile={"experience_level": "beginner"}
        )
        assert "beginner" in result.adaptations[0].lower()

    def test_generate_protocol_low_biorhythm(self) -> None:
        br = BiorhythmState(
            physical=-0.5, emotional=-0.5, intellectual=-0.3, intuitive=-0.4, composite=-0.5
        )
        result = AdaptiveProtocolGenerator().generate("focus", biorhythm=br)
        assert any("biorhythm" in a.lower() for a in result.adaptations)

    def test_generate_protocol_advanced_profile_no_beginner_adaptation(self) -> None:
        result = AdaptiveProtocolGenerator().generate(
            "focus", user_profile={"experience_level": "advanced"}
        )
        assert not any("beginner" in a.lower() for a in result.adaptations)

    def test_get_user_patterns(self) -> None:
        eng = AdvancedAISuite()
        assert eng.get_user_patterns("u1")["sessions"] == 0
        eng.record_session_outcome("u1", "focus", "deep_focus", 0.8, 30)
        assert eng.get_user_patterns("u1")["sessions"] == 1

    def test_singleton(self) -> None:
        advancedai_module._instance = None
        assert erase_user_data("u1") == 0
        e1 = get_suite()
        e2 = get_suite()
        assert e1 is e2
        e1.set_user_birth_date("u1", date(1990, 5, 1))
        e1.record_session_outcome("u1", "focus", "focus", 0.8, 25)
        e1.record_session_outcome("u1", "sleep", "sleep", 0.9, 30)
        e1.set_user_birth_date("u2", date(1992, 8, 9))
        e1.record_session_outcome("u2", "focus", "focus", 0.7, 20)
        assert erase_user_data("u1") == 3
        assert erase_user_data("u1") == 0
        assert e1.get_biorhythm("u1") is None
        assert e1.get_user_patterns("u1") == {"sessions": 0, "patterns": []}
        assert e1.get_biorhythm("u2") is not None
        assert e1.get_user_patterns("u2")["sessions"] == 1
        advancedai_module._instance = None

    def test_coaching_styles(self) -> None:
        eng = AdvancedAISuite()
        assert (
            eng.chat("u1", "I feel stressed", CoachingStyle.SCIENTIFIC).mood_detected == "stressed"
        )
        assert eng.chat("u1", "I'm tired", CoachingStyle.MEDITATIVE).mood_detected == "tired"
        assert eng.chat("u1", "hello", CoachingStyle.HOLISTIC).mood_detected == "neutral"


class TestHelperFunctions:
    """The ultradian-cycle and optimal-activity helpers, exercised directly."""

    def test_ultradian_score_sleeping_hours(self) -> None:
        # 23 hours awake (wrapped) is past the 16-hour ceiling → rest floor.
        assert _ultradian_score(wake_hour=7, current_hour=6) == 0.1

    def test_ultradian_score_in_unit_range(self) -> None:
        for current in range(7, 22):
            score = _ultradian_score(wake_hour=7, current_hour=current)
            assert 0.0 <= score <= 1.0

    def test_optimal_activities_rest_fallback(self) -> None:
        acts = _optimal_activities(
            {"physical": 0.0, "intellectual": 0.0, "emotional": 0.0, "intuitive": 0.0}
        )
        assert acts == ["rest and recovery"]

    def test_optimal_activities_high_state(self) -> None:
        acts = _optimal_activities(
            {"physical": 0.8, "intellectual": 0.8, "emotional": 0.8, "intuitive": 0.8}
        )
        assert "exercise" in acts
        assert "creative work" in acts


def _clock_at(hour: int, minute: int = 0) -> Callable[[], datetime]:
    """Return a clock that always shows this time of one day."""
    return lambda: datetime(2026, 12, 23, hour, minute, tzinfo=UTC)


class TestSessionRecommenderInternals:
    """The biorhythm- and biometric-aware scoring branches and personalisation factors."""

    def test_predict_uses_biorhythm_factors(self) -> None:
        pe = SessionRecommender()
        br = BiorhythmState(
            physical=0.0, emotional=0.0, intellectual=0.5, intuitive=0.0, composite=-0.3
        )
        rec = pe.predict_optimal_session("u1", biorhythm=br, goals=["focus", "relaxation"])
        assert "biorhythm state" in rec.personalization_factors

    def test_predict_uses_biometric_factors(self) -> None:
        pe = SessionRecommender()
        rec = pe.predict_optimal_session(
            "u1", biometrics={"hrv": 20}, goals=["relaxation", "focus"]
        )
        assert "current biometrics" in rec.personalization_factors

    def test_effectiveness_is_the_mean_of_the_users_own_recent_ratings(self) -> None:
        """Effectiveness is the mean of the user's own recent ratings."""
        pe = SessionRecommender()
        for value in (0.0, 0.0, 0.2, 0.4, 0.6, 0.8, 1.0):
            pe.record_session("u1", {"goal": "focus", "effectiveness": value})
        pe.record_session("u1", {"goal": "sleep", "effectiveness": 0.0})
        pe.record_session("u1", {"goal": "focus", "effectiveness": float("nan")})
        pe.record_session("u1", {"goal": "focus"})
        pe.record_session("u2", {"goal": "focus", "effectiveness": 0.0})
        rec = pe.predict_optimal_session("u1", goals=["focus"])
        assert rec.predicted_effectiveness == 0.6  # the last five finite focus ratings
        assert rec.effectiveness_basis == "own_recorded_ratings"
        assert rec.recorded_ratings == 5
        assert rec.confidence is None

    @pytest.mark.parametrize(
        ("hour", "goal", "score"),
        [
            (0, "focus", 0.6),
            (5, "sleep", 0.6),
            (6, "meditation", 1.0),
            (9, "meditation", 1.0),
            (10, "focus", 1.0),
            (13, "energy", 1.0),
            (14, "relaxation", 0.8),
            (16, "creativity", 0.9),
            (20, "sleep", 1.0),
            (23, "relaxation", 1.0),
        ],
    )
    def test_the_hour_of_the_day_selects_the_score_of_a_goal(
        self, hour: int, goal: str, score: float
    ) -> None:
        """Each part of the day has its own scores, and the night has one neutral score."""
        pe = SessionRecommender(_clock_at(hour, 59))
        rec = pe.predict_optimal_session("u1", goals=[goal])
        assert rec.heuristic_score == score
        assert rec.optimal_time == f"{hour:02d}:00"

    def test_the_highest_score_of_the_hour_wins(self) -> None:
        """The same goals are ranked differently in the morning and in the evening."""
        goals = ["focus", "sleep", "meditation"]
        ranked = {}
        for hour in (7, 11, 21):
            pe = SessionRecommender(_clock_at(hour))
            rec = pe.predict_optimal_session("u1", goals=goals)
            ranked[hour] = [rec.recommended_goal, *rec.alternatives]
        assert ranked == {
            7: ["meditation", "focus", "sleep"],
            11: ["focus", "meditation", "sleep"],
            21: ["sleep", "meditation", "focus"],
        }

    def test_a_heuristic_score_above_one_is_never_reported_as_effectiveness(self) -> None:
        """A heuristic score above one is never reported as effectiveness."""
        # The evening value of relaxation and both bonuses add up to 1.35.
        pe = SessionRecommender(_clock_at(20))
        biorhythm = BiorhythmState(0.0, 0.0, 0.0, 0.0, -0.9)
        rec = pe.predict_optimal_session(
            "u1", biorhythm=biorhythm, biometrics={"hrv": 10}, goals=["relaxation"]
        )
        assert rec.heuristic_score == 1.35
        assert rec.predicted_effectiveness is None


def test_coaching_lines_state_no_outcome_figures() -> None:
    """The coach states no percentages or physiological mechanisms as facts."""
    for style_map in _COACH_RESPONSES.values():
        for entry in style_map.values():
            text = f"{entry['message']} {entry['encouragement']}"
            assert "%" not in text
            for term in (
                "Cortisol",
                "Glymphatic",
                "neuroplasticity",
                "HPA axis",
                "Thalamocortical",
            ):
                assert term not in text


class TestAdvancedAIPerformance:
    """Recommendation and protocol generation run on each coaching turn."""

    def test_recommend_and_generate_budget(self) -> None:
        eng = AdvancedAISuite()
        eng.set_user_birth_date("u1", date(1990, 1, 1))
        start = time.perf_counter()
        for _ in range(2_000):
            eng.get_recommendation("u1")
            eng.generate_protocol("focus", current_state={"stress_level": 8})
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"recommend+generate too slow: {elapsed:.3f}s"


class TestNumericHintGuard:
    """A free-form client biometric / state reading is coerced, not trusted.

    ``biometrics`` and ``current_state`` are ``dict[str, Any]`` client fields,
    so Pydantic leaves the values raw; a non-numeric reading must reject with a
    typed ``ValueError`` refusal the route turns into a 400. Overflow and
    nonfinite hints are refused before scoring rather than silently accepted.
    """

    @pytest.mark.parametrize("good", [88, 88.5, "72", "99.5", True])
    def test_numeric_hint_accepts_numeric_like(self, good: str | float) -> None:
        assert _numeric_hint(good, "hrv") == float(good)

    @pytest.mark.parametrize("bad", ["abc", None, [1, 2], {"x": 1}])
    def test_numeric_hint_rejects_non_numeric(self, bad: object) -> None:
        with pytest.raises(ValueError, match="'hrv' must be numeric"):
            _numeric_hint(bad, "hrv")
        for non_finite in (10**400, float("nan"), float("inf"), float("-inf"), "nan", "inf"):
            with pytest.raises(ValueError, match="'hrv' must be finite"):
                _numeric_hint(non_finite, "hrv")

    @pytest.mark.parametrize("bad", ["fast", None, [1]])
    def test_predict_rejects_non_numeric_hrv(self, bad: object) -> None:
        pe = SessionRecommender()
        with pytest.raises(ValueError, match="'hrv' must be numeric"):
            pe.predict_optimal_session("u1", biometrics={"hrv": bad}, goals=["relaxation"])

    def test_predict_accepts_numeric_string_hrv(self) -> None:
        pe = SessionRecommender()
        rec = pe.predict_optimal_session("u1", biometrics={"hrv": "20"}, goals=["relaxation"])
        assert "current biometrics" in rec.personalization_factors

    @pytest.mark.parametrize("bad", ["high", None, [1]])
    def test_generate_rejects_non_numeric_stress(self, bad: object) -> None:
        gen = AdaptiveProtocolGenerator()
        with pytest.raises(ValueError, match="'stress_level' must be numeric"):
            gen.generate("focus", current_state={"stress_level": bad})

    def test_generate_rejects_non_numeric_fatigue(self) -> None:
        gen = AdaptiveProtocolGenerator()
        with pytest.raises(ValueError, match="'fatigue_level' must be numeric"):
            gen.generate("focus", current_state={"fatigue_level": "tired"})

    def test_generate_accepts_numeric_string_state(self) -> None:
        gen = AdaptiveProtocolGenerator()
        proto = gen.generate("focus", current_state={"stress_level": "9", "fatigue_level": "8"})
        assert "beat frequency lowered for high-stress state" in proto.adaptations
        assert "session duration extended for recovery" in proto.adaptations
