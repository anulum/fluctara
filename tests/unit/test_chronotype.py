# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Chronotype
"""Tests for the chronotype circadian timing model.

Covers MEQ classification across the five bands (Horne & Östberg 1976),
profile construction from MEQ score and from sleep logs, the two-process
state estimate (Process S sleep pressure, Process C circadian sinusoid,
melatonin and cortisol envelopes), every circadian-phase classification,
phase-specific frequency lookup, per-goal session recommendation and
duration, alertness-to-intensity mapping, and an estimate_state timing
budget.
"""

from __future__ import annotations

import time
from typing import Any

import pytest

from fluctara.protocols.chronotype import (
    Chronotype,
    ChronotypeProfile,
    CircadianPhase,
    CircadianState,
    SessionGoal,
    _determine_phase,
    alertness_to_intensity,
    classify_meq,
    estimate_state,
    get_frequencies,
    profile_from_meq,
    profile_from_sleep_logs,
    recommend_session,
)
from tests.unit._perf_budget import perf_budget


class TestChronotype:
    def test_classify_meq_definite_morning(self) -> None:
        assert classify_meq(75) == Chronotype.DEFINITE_MORNING

    def test_classify_meq_moderate_morning(self) -> None:
        assert classify_meq(65) == Chronotype.MODERATE_MORNING

    def test_classify_meq_neither(self) -> None:
        assert classify_meq(50) == Chronotype.NEITHER

    def test_classify_meq_moderate_evening(self) -> None:
        assert classify_meq(35) == Chronotype.MODERATE_EVENING

    def test_classify_meq_definite_evening(self) -> None:
        assert classify_meq(20) == Chronotype.DEFINITE_EVENING

    def test_classify_meq_out_of_range(self) -> None:
        assert classify_meq(5) == Chronotype.NEITHER
        assert classify_meq(100) == Chronotype.NEITHER

    def test_profile_from_meq(self) -> None:
        p = profile_from_meq(50)
        assert p.chronotype == Chronotype.NEITHER
        assert p.wake_hour == 7.0
        assert p.sleep_hour == 23.0

    def test_profile_from_meq_morning(self) -> None:
        p = profile_from_meq(75)
        assert p.chronotype == Chronotype.DEFINITE_MORNING
        assert p.wake_hour == 5.5

    def test_profile_from_meq_evening(self) -> None:
        p = profile_from_meq(25)
        assert p.chronotype == Chronotype.DEFINITE_EVENING
        assert p.wake_hour == 9.0

    def test_profile_from_sleep_logs(self) -> None:
        wakes = [7.0, 7.0, 7.0]
        sleeps = [23.0, 23.0, 23.0]
        p = profile_from_sleep_logs(wakes, sleeps)
        assert isinstance(p, ChronotypeProfile)

    def test_profile_from_sleep_logs_early_riser(self) -> None:
        wakes = [5.0, 5.0, 5.0]
        sleeps = [21.0, 21.0, 21.0]
        p = profile_from_sleep_logs(wakes, sleeps)
        assert p.chronotype in (Chronotype.DEFINITE_MORNING, Chronotype.MODERATE_MORNING)

    def test_profile_from_sleep_logs_no_wraparound(self) -> None:
        # Wake hour numerically past the sleep hour: no +24 wrap applied
        # (covers the w >= s branch of the mid-sleep calculation).
        p = profile_from_sleep_logs([8.0], [6.0])
        assert isinstance(p, ChronotypeProfile)

    def test_estimate_state(self) -> None:
        p = profile_from_meq(50)
        state = estimate_state(p, 9.0)
        assert isinstance(state, CircadianState)
        assert 0 <= state.alertness <= 1
        assert 0 <= state.sleep_pressure <= 1
        assert state.melatonin >= 0
        assert state.cortisol >= 0

    def test_estimate_state_with_sleep_debt(self) -> None:
        p = profile_from_meq(50)
        state = estimate_state(p, 9.0, sleep_debt_h=5.0)
        assert state.sleep_pressure > 0

    def test_estimate_state_wake_transition(self) -> None:
        p = profile_from_meq(50)
        state = estimate_state(p, p.wake_hour + 0.2)
        assert state.phase == CircadianPhase.WAKE_TRANSITION

    def test_estimate_state_sleep_onset(self) -> None:
        """High debt after twenty waking hours reaches the sleep-onset phase and pressure cap."""
        p = profile_from_meq(50)
        state = estimate_state(p, (p.wake_hour + 20) % 24, sleep_debt_h=10.0)
        assert state.phase == CircadianPhase.SLEEP_ONSET
        assert state.sleep_pressure == 1.0
        assert 0.0 <= state.alertness <= 1.0

    def test_get_frequencies_all_phases(self) -> None:
        for phase in CircadianPhase:
            result = get_frequencies(phase)
            assert "primary_hz" in result
            assert "carrier_hz" in result
            assert "additional_hz" in result

    def test_recommend_session_focus(self) -> None:
        p = profile_from_meq(50)
        result = recommend_session(p, SessionGoal.FOCUS_WORK, 10.0)
        assert result["goal"] == "focus_work"
        assert "frequencies" in result
        assert "intensity_modifier" in result
        assert "recommended_duration_min" in result

    def test_recommend_session_sleep(self) -> None:
        p = profile_from_meq(50)
        result = recommend_session(p, SessionGoal.SLEEP_INDUCTION, 23.0)
        assert result["recommended_duration_min"] == 45

    def test_recommend_session_morning(self) -> None:
        p = profile_from_meq(50)
        result = recommend_session(p, SessionGoal.MORNING_ACTIVATION, 7.0)
        assert result["recommended_duration_min"] == 15

    def test_recommend_session_creativity(self) -> None:
        p = profile_from_meq(50)
        result = recommend_session(p, SessionGoal.CREATIVITY, 14.0)
        assert result["recommended_duration_min"] == 20

    def test_recommend_session_afternoon_recovery(self) -> None:
        p = profile_from_meq(50)
        result = recommend_session(p, SessionGoal.AFTERNOON_RECOVERY, 14.0)
        assert result["recommended_duration_min"] == 15

    def test_recommend_session_evening_wind_down(self) -> None:
        p = profile_from_meq(50)
        result = recommend_session(p, SessionGoal.EVENING_WIND_DOWN, 20.0)
        assert result["recommended_duration_min"] == 20

    def test_recommend_session_sleep_preparation(self) -> None:
        p = profile_from_meq(50)
        result = recommend_session(p, SessionGoal.SLEEP_PREPARATION, 22.0)
        assert result["recommended_duration_min"] == 30

    def test_alertness_to_intensity_sleep(self) -> None:
        val = alertness_to_intensity(0.5, SessionGoal.SLEEP_PREPARATION)
        assert 0.5 <= val <= 1.0

    def test_alertness_to_intensity_focus(self) -> None:
        val = alertness_to_intensity(0.8, SessionGoal.FOCUS_WORK)
        assert val > 0.7

    def test_alertness_to_intensity_creativity(self) -> None:
        val = alertness_to_intensity(0.5, SessionGoal.CREATIVITY)
        assert 0.8 <= val <= 1.2

    def test_alertness_to_intensity_sleep_induction(self) -> None:
        val = alertness_to_intensity(0.2, SessionGoal.SLEEP_INDUCTION)
        assert val >= 0.5

    def test_alertness_to_intensity_morning_activation(self) -> None:
        val = alertness_to_intensity(1.0, SessionGoal.MORNING_ACTIVATION)
        assert val >= 0.7

    def test_all_session_goals_have_duration(self) -> None:
        p = profile_from_meq(50)
        for goal in SessionGoal:
            result = recommend_session(p, goal, 12.0)
            assert result["recommended_duration_min"] > 0

    def test_determine_phase_wake_maintenance(self) -> None:
        p = profile_from_meq(50)
        state = estimate_state(p, p.wake_hour + 3)
        assert state.phase == CircadianPhase.WAKE_MAINTENANCE

    def test_estimate_state_reaches_post_lunch_dip_when_alertness_drops(self) -> None:
        """Low alertness between 4 and 7 hours awake classifies as POST_LUNCH_DIP."""
        p = profile_from_meq(50)
        rested = estimate_state(p, p.wake_hour + 4.2, sleep_debt_h=0.0)
        assert rested.phase == CircadianPhase.WAKE_MAINTENANCE
        assert rested.alertness >= 0.5

        fatigued = estimate_state(p, p.wake_hour + 4.2, sleep_debt_h=11.0)
        assert fatigued.alertness < 0.5
        assert fatigued.sleep_pressure <= 0.8
        assert fatigued.phase == CircadianPhase.POST_LUNCH_DIP

    def test_determine_phase_evening(self) -> None:
        p = profile_from_meq(50)
        state = estimate_state(p, p.wake_hour + 11)
        assert state.phase in (
            CircadianPhase.EVENING_PEAK,
            CircadianPhase.SLEEP_PRESSURE,
            CircadianPhase.WAKE_MAINTENANCE,
        )


class TestDeterminePhase:
    """Direct coverage of every reachable _determine_phase branch."""

    @pytest.mark.parametrize(
        ("hours_awake", "alertness", "sleep_pressure", "expected"),
        [
            (0.2, 0.5, 0.3, CircadianPhase.WAKE_TRANSITION),
            (5.0, 0.5, 0.9, CircadianPhase.SLEEP_ONSET),
            (2.0, 0.1, 0.5, CircadianPhase.DEEP_SLEEP),
            (3.0, 0.6, 0.3, CircadianPhase.WAKE_MAINTENANCE),
            (5.5, 0.4, 0.3, CircadianPhase.POST_LUNCH_DIP),
            (13.0, 0.3, 0.6, CircadianPhase.SLEEP_PRESSURE),
            (11.0, 0.5, 0.4, CircadianPhase.EVENING_PEAK),
            (9.0, 0.5, 0.3, CircadianPhase.WAKE_MAINTENANCE),
        ],
    )
    def test_branch(
        self, hours_awake: Any, alertness: Any, sleep_pressure: Any, expected: Any
    ) -> Any:
        assert _determine_phase(hours_awake, alertness, sleep_pressure) == expected


class TestCircadianEnvelopes:
    """Process S/C, melatonin and cortisol envelopes stay within physical bounds."""

    def test_envelopes_bounded_across_the_day(self) -> None:
        p = profile_from_meq(50)
        for hour in range(0, 24):
            state = estimate_state(p, float(hour))
            assert 0.0 <= state.alertness <= 1.0
            assert 0.0 <= state.sleep_pressure <= 1.0
            assert 0.0 <= state.melatonin <= 1.0
            assert 0.0 <= state.cortisol <= 1.0
            assert -0.5 <= state.circadian_drive <= 0.5

    def test_sleep_debt_raises_pressure(self) -> None:
        p = profile_from_meq(50)
        rested = estimate_state(p, 12.0, sleep_debt_h=0.0)
        tired = estimate_state(p, 12.0, sleep_debt_h=8.0)
        assert tired.sleep_pressure >= rested.sleep_pressure


class TestChronotypePerformance:
    """estimate_state runs the two-process trigonometry on the request path."""

    def test_estimate_state_budget(self) -> None:
        p = profile_from_meq(50)
        start = time.perf_counter()
        for i in range(20_000):
            estimate_state(p, float(i % 24), sleep_debt_h=1.0)
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(3.0), f"estimate_state too slow: {elapsed:.3f}s for 20k calls"
