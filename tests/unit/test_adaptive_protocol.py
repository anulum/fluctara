# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Adaptive Protocol
"""Tests for the adaptive protocol optimisation engine.

Covers profile creation and caching, session recording with the modality EMA,
response-pattern classification (dominant and low-variance multimodal), the
morning/afternoon/evening effectiveness updates, comfort-driven intensity
shifts, IAF first-detection and EMA, optimisation with insufficient and
sufficient data including the empty-parameter fallback and the IAF frequency
offset, all six optimisation goals, time-of-day rationale and multipliers
driven by a patched clock across every band, modality recommendation,
alternative suggestion, and insights with and without history and without
modality data. The engine is pure in-memory learning with no Rust path. A
processor-time budget guards bulk recording and optimisation.
"""

from __future__ import annotations

import datetime as datetime_module
import time
from datetime import datetime
from typing import Any, cast

import pytest

from fluctara.protocols.adaptive import (
    AdaptiveProfile,
    AdaptiveProtocolTuner,
    OptimizationGoal,
    ResponsePattern,
    SessionRecord,
)
from tests.account_clock import create_clock_account, set_local_hour
from tests.unit._optional import must
from tests.unit._perf_budget import perf_budget


def _record(
    user_id: str, protocol: str, avg_ent: float, *, hour: int = 10, **kw: Any
) -> SessionRecord:
    """Build a synthetic ``SessionRecord`` at the requested hour and entrainment score."""
    return SessionRecord(
        session_id=f"s_{avg_ent}_{hour}",
        user_id=user_id,
        timestamp=datetime(2026, 1, 1, hour, 0, 0),
        protocol_name=protocol,
        duration_s=1800,
        avg_entrainment=avg_ent,
        **kw,
    )


def _patch_clock(monkeypatch: Any, hour: int) -> None:
    """Force ``datetime.now()`` inside the engine to a fixed hour."""
    fixed = datetime_module.datetime(2026, 1, 1, hour, 30, 0)

    class _FixedClock(datetime_module.datetime):
        @classmethod
        def now(cls, tz: Any = None) -> Any:
            return fixed

    monkeypatch.setattr(datetime_module, "datetime", _FixedClock)


class TestProfile:
    """Default profile initialisation and per-user caching."""

    def test_new_profile_has_defaults(self) -> None:
        """Fresh profiles begin multimodal with zero sessions and neutral weights."""
        engine = AdaptiveProtocolTuner()
        profile = engine.get_profile("u1")
        assert profile.response_pattern == ResponsePattern.MULTIMODAL
        assert profile.sessions_analyzed == 0
        assert profile.modality_effectiveness["audio_binaural"] == 0.5

    def test_profile_is_cached(self) -> None:
        """Repeated profile lookups for a user return the same instance."""
        engine = AdaptiveProtocolTuner()
        assert engine.get_profile("u1") is engine.get_profile("u1")


class TestRecordSession:
    """Session recording, modality EMA, classification, circadian updates, and IAF."""

    def test_modality_ema_moves_toward_score(self) -> None:
        """Recording a high modality score moves its EMA upward."""
        engine = AdaptiveProtocolTuner()
        engine.record_session(
            _record("u1", "deep_relaxation", 75.0, modality_scores={"audio_binaural": 0.9})
        )
        profile = engine.get_profile("u1")
        assert profile.sessions_analyzed == 1
        assert profile.modality_effectiveness["audio_binaural"] > 0.5

    def test_dominant_response_pattern(self) -> None:
        """High variance across modality categories selects the dominant pattern."""
        engine = AdaptiveProtocolTuner()
        engine.record_session(
            _record(
                "u1",
                "p",
                70.0,
                modality_scores={"audio_binaural": 0.9, "visual_photic": 0.1, "haptic": 0.1},
            )
        )
        assert engine.get_profile("u1").response_pattern == ResponsePattern.AUDIO_DOMINANT

    def test_low_variance_classifies_multimodal(self) -> None:
        """Balanced modality scores classify the user as multimodal."""
        engine = AdaptiveProtocolTuner()
        engine.record_session(
            _record(
                "u1",
                "p",
                70.0,
                modality_scores={
                    "audio_x": 0.5,
                    "visual_y": 0.5,
                    "haptic_z": 0.5,
                    "neuro_w": 0.5,
                },
            )
        )
        assert engine.get_profile("u1").response_pattern == ResponsePattern.MULTIMODAL

    def test_morning_effectiveness_update(self) -> None:
        """Morning sessions update only ``morning_eff``."""
        engine = AdaptiveProtocolTuner()
        engine.record_session(_record("u1", "p", 80.0, hour=8))
        profile = engine.get_profile("u1")
        assert profile.morning_eff != 0.5
        assert profile.afternoon_eff == 0.5

    def test_afternoon_effectiveness_update(self) -> None:
        """Afternoon sessions update only ``afternoon_eff``."""
        engine = AdaptiveProtocolTuner()
        engine.record_session(_record("u1", "p", 80.0, hour=14))
        profile = engine.get_profile("u1")
        assert profile.afternoon_eff != 0.5
        assert profile.morning_eff == 0.5

    def test_evening_effectiveness_update(self) -> None:
        """Evening sessions update only ``evening_eff``."""
        engine = AdaptiveProtocolTuner()
        engine.record_session(_record("u1", "p", 80.0, hour=21))
        profile = engine.get_profile("u1")
        assert profile.evening_eff != 0.5
        assert profile.morning_eff == 0.5

    def test_high_comfort_raises_intensity(self) -> None:
        """High user comfort nudges preferred intensity upward."""
        engine = AdaptiveProtocolTuner()
        engine.record_session(_record("u1", "p", 70.0, user_comfort=0.9))
        assert engine.get_profile("u1").intensity_pref > 0.5

    def test_low_comfort_lowers_intensity(self) -> None:
        """Low user comfort nudges preferred intensity downward."""
        engine = AdaptiveProtocolTuner()
        engine.record_session(_record("u1", "p", 70.0, user_comfort=0.1))
        assert engine.get_profile("u1").intensity_pref < 0.5

    def test_neutral_comfort_leaves_intensity_unchanged(self) -> None:
        """Neutral user comfort leaves preferred intensity at its default."""
        engine = AdaptiveProtocolTuner()
        engine.record_session(_record("u1", "p", 70.0, user_comfort=0.5))
        assert engine.get_profile("u1").intensity_pref == 0.5

    def test_iaf_first_detection(self) -> None:
        """The first measured alpha peak sets the profile IAF directly."""
        engine = AdaptiveProtocolTuner()
        engine.record_session(_record("u1", "alpha", 65.0, eeg_alpha_peak=10.5))
        assert engine.get_profile("u1").iaf_hz == 10.5

    def test_iaf_ema_after_first(self) -> None:
        """Subsequent alpha peaks blend into the profile IAF via EMA."""
        engine = AdaptiveProtocolTuner()
        engine.record_session(_record("u1", "alpha", 65.0, eeg_alpha_peak=10.0))
        engine.record_session(_record("u1", "alpha", 65.0, eeg_alpha_peak=12.0))
        iaf = must(engine.get_profile("u1").iaf_hz)
        assert 10.0 < iaf < 12.0


class TestOptimize:
    """Protocol parameter optimisation with and without prior session history."""

    def test_insufficient_data_uses_defaults(self) -> None:
        """Users without history receive low-confidence default parameters."""
        engine = AdaptiveProtocolTuner()
        opt = engine.optimize("u1", "deep_relaxation")
        assert opt.confidence < 0.5
        assert "Insufficient" in opt.rationale[0]

    def test_with_history_uses_best_observed(self) -> None:
        """Sufficient history raises confidence and cites the session count."""
        engine = AdaptiveProtocolTuner()
        for i in range(5):
            engine.record_session(
                _record(
                    "u1",
                    "deep_relaxation",
                    60.0 + i * 5,
                    parameters={"intensity": 0.5 + i * 0.05, "ramp_s": 30.0},
                )
            )
        opt = engine.optimize("u1", "deep_relaxation")
        assert opt.confidence >= 0.5
        assert opt.predicted_effectiveness > 0
        assert any("Based on 5 sessions" in r for r in opt.rationale)

    def test_best_observed_empty_parameters_fall_back_to_defaults(self) -> None:
        """Sessions recorded without parameters fall back to default keys."""
        engine = AdaptiveProtocolTuner()
        for i in range(3):
            engine.record_session(_record("u1", "deep_relaxation", 60.0 + i))
        opt = engine.optimize("u1", "deep_relaxation")
        # No parameters were recorded, so defaults populate the optimisation.
        assert "intensity" in opt.parameters
        assert "ramp_s" in opt.parameters

    def test_iaf_offset_applied_for_alpha_protocol(self) -> None:
        """Alpha protocols apply the user's measured IAF offset from 10.0 Hz."""
        engine = AdaptiveProtocolTuner()
        engine.record_session(_record("u1", "alpha_calm", 65.0, eeg_alpha_peak=11.0))
        opt = engine.optimize("u1", "alpha_calm")
        assert opt.parameters["freq_offset_hz"] == 1.0  # 11.0 - 10.0
        assert any("IAF adjustment" in r for r in opt.rationale)


class TestGoals:
    """Optimisation goal adjustments and unknown-goal pass-through."""

    def _opt(self, goal: Any) -> Any:
        """Run ``optimize`` on a fresh tuner for ``goal``."""
        engine = AdaptiveProtocolTuner()
        return engine.optimize("u1", "deep_relaxation", goal)

    def test_maximize_entrainment(self) -> None:
        """Maximising entrainment records the goal in the rationale."""
        opt = self._opt(OptimizationGoal.MAXIMIZE_ENTRAINMENT)
        assert "Goal: maximize_entrainment" in opt.rationale

    def test_minimize_time(self) -> None:
        """Minimising time respects the 10 s minimum ramp floor."""
        opt = self._opt(OptimizationGoal.MINIMIZE_TIME)
        assert opt.parameters["ramp_s"] >= 10.0

    def test_maximize_coherence(self) -> None:
        """Maximising coherence keeps intensity at or below 0.5."""
        opt = self._opt(OptimizationGoal.MAXIMIZE_COHERENCE)
        assert opt.parameters["intensity"] <= 0.5

    def test_balance_comfort(self) -> None:
        """Balancing comfort preserves at least a 30 s ramp."""
        opt = self._opt(OptimizationGoal.BALANCE_COMFORT)
        assert opt.parameters["ramp_s"] >= 30.0

    def test_deep_state(self) -> None:
        """Deep-state optimisation preserves an extended ramp."""
        opt = self._opt(OptimizationGoal.DEEP_STATE)
        assert opt.parameters["ramp_s"] >= 30.0

    def test_quick_recovery(self) -> None:
        """Quick-recovery optimisation keeps intensity at or above 0.3."""
        opt = self._opt(OptimizationGoal.QUICK_RECOVERY)
        assert opt.parameters["intensity"] >= 0.3

    def test_unknown_goal_leaves_params_unchanged(self) -> None:
        """An unrecognised goal returns the input parameter dictionary unchanged."""
        # Defensive branch: a goal outside the enum matches no clause and the
        # parameters pass through untouched.
        engine = AdaptiveProtocolTuner()
        params = {"intensity": 0.5, "ramp_s": 30.0}
        result = engine._apply_goal(
            params, cast("Any", "not_a_real_goal"), engine.get_profile("u1")
        )
        assert result == params


class TestResponsePatternDefaults:
    """Response-pattern ramp and phase duration default scaling."""

    def test_slow_responder_extends_ramp(self) -> None:
        """Slow responders receive a 1.3× phase duration multiplier."""
        engine = AdaptiveProtocolTuner()
        profile = engine.get_profile("u1")
        profile.response_pattern = ResponsePattern.SLOW_RESPONDER
        opt = engine.optimize("u1", "deep_relaxation", OptimizationGoal.BALANCE_COMFORT)
        assert opt.parameters["phase_duration_mult"] == 1.3

    def test_fast_responder_shortens_ramp(self) -> None:
        """Fast responders receive a 0.8× phase duration multiplier."""
        engine = AdaptiveProtocolTuner()
        profile = engine.get_profile("u1")
        profile.response_pattern = ResponsePattern.FAST_RESPONDER
        opt = engine.optimize("u1", "deep_relaxation", OptimizationGoal.BALANCE_COMFORT)
        assert opt.parameters["phase_duration_mult"] == 0.8


class TestTimeOfDay:
    """Circadian band rationale and effectiveness multiplier scaling."""

    def test_morning_rationale_and_multiplier(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Morning hours attach morning rationale and positive prediction."""
        engine = AdaptiveProtocolTuner()
        engine.record_session(_record("u1", "p", 80.0, parameters={"intensity": 0.6}))
        engine.record_session(_record("u1", "p", 82.0, parameters={"intensity": 0.6}))
        engine.record_session(_record("u1", "p", 84.0, parameters={"intensity": 0.6}))
        _patch_clock(monkeypatch, 9)
        opt = engine.optimize("u1", "p")
        assert any("Morning" in r for r in opt.rationale)
        assert opt.predicted_effectiveness > 0

    def test_afternoon_rationale_and_multiplier(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Afternoon hours attach afternoon rationale."""
        engine = AdaptiveProtocolTuner()
        engine.record_session(_record("u1", "p", 80.0, parameters={"intensity": 0.6}))
        _patch_clock(monkeypatch, 14)
        opt = engine.optimize("u1", "p")
        assert any("Afternoon" in r for r in opt.rationale)

    def test_evening_rationale_and_multiplier(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Evening hours attach evening rationale."""
        engine = AdaptiveProtocolTuner()
        engine.record_session(_record("u1", "p", 80.0, parameters={"intensity": 0.6}))
        _patch_clock(monkeypatch, 22)
        opt = engine.optimize("u1", "p")
        assert any("Evening" in r for r in opt.rationale)

    def test_rationale_reports_the_actual_multiplier_used_in_prediction(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Time-of-day rationale cites the exact multiplier applied to prediction."""
        # The rationale states the real multiplier, not a bare "adjustment applied",
        # and that multiplier is exactly what scales the predicted effectiveness.
        engine = AdaptiveProtocolTuner()
        for score in (80.0, 82.0, 84.0):
            engine.record_session(_record("u1", "p", score, hour=9, parameters={"intensity": 0.6}))
        _patch_clock(monkeypatch, 9)
        opt = engine.optimize("u1", "p")
        morning_eff = engine.get_profile("u1").morning_eff
        assert any(f"Morning response multiplier {morning_eff:.2f}" in r for r in opt.rationale)
        assert not any("adjustment applied" in r for r in opt.rationale)
        assert opt.predicted_effectiveness == pytest.approx(round(84.0 * morning_eff, 1))


class TestRecommendModalities:
    """Modality ranking and state-bonus prioritisation."""

    def test_returns_capped_scored_list(self) -> None:
        """Modality recommendations cap at ``max_n`` and rank binaural audio first for theta."""
        engine = AdaptiveProtocolTuner()
        recs = engine.recommend_modalities("u1", "theta", max_n=3)
        assert len(recs) == 3
        assert all({"modality", "score", "intensity"} <= set(r) for r in recs)
        # State bonus pushes theta-favoured audio_binaural to the top.
        assert recs[0]["modality"] == "audio_binaural"


class TestAlternatives:
    """Alternative protocol suggestions."""

    def test_alternatives_exclude_current(self) -> None:
        """Suggested alternatives omit the currently optimised protocol."""
        engine = AdaptiveProtocolTuner()
        opt = engine.optimize("u1", "gamma_40hz")
        assert "gamma_40hz" not in opt.alternatives
        assert len(opt.alternatives) == 2


class TestInsights:
    """User session insights across empty, populated, and modality-free histories."""

    def test_no_history(self) -> None:
        """Users with zero sessions receive the empty-history message."""
        engine = AdaptiveProtocolTuner()
        insights = engine.get_insights("u1")
        assert insights["sessions"] == 0
        assert insights["insights"] == ["No session history yet"]

    def test_with_history(self) -> None:
        """Recorded sessions aggregate count, mean entrainment, and best score."""
        engine = AdaptiveProtocolTuner()
        for score in (60.0, 70.0, 80.0):
            engine.record_session(_record("u1", "focus", score))
        insights = engine.get_insights("u1")
        assert insights["sessions"] == 3
        assert insights["avg_entrainment"] == 70.0
        assert insights["best_session"]["score"] == 80.0

    def test_without_modality_effectiveness(self) -> None:
        """Profiles lacking modality scores report ``best_modality == 'unknown'``."""
        engine = AdaptiveProtocolTuner()
        engine._profiles["u1"] = AdaptiveProfile(user_id="u1")  # empty modality map
        engine._history["u1"] = [_record("u1", "p", 50.0)]
        insights = engine.get_insights("u1")
        assert insights["best_modality"] == "unknown"


class TestPerformance:
    """Bulk recording and optimisation timing guard."""

    def test_bulk_record_and_optimize(self) -> None:
        """500 records and 100 optimisations complete within the processor-time budget."""
        engine = AdaptiveProtocolTuner()
        start = time.thread_time()
        for i in range(500):
            engine.record_session(
                _record("u1", "deep_relaxation", 60.0 + (i % 30), parameters={"intensity": 0.5})
            )
        for _ in range(100):
            engine.optimize("u1", "deep_relaxation")
        elapsed = time.thread_time() - start
        assert elapsed < perf_budget(6.0), f"bulk record+optimize took {elapsed:.3f}s"


def test_zone_change_reclassifies_records_before_the_next_update() -> None:
    """Move the same UTC records to the evening without reapplying other learning.

    The records carry the current UTC hour, so that one offset puts them and the next
    prediction into the same local period at any time of day.
    """
    owner = create_clock_account()
    hour = datetime.now(datetime_module.UTC).hour
    set_local_hour(owner, hour, 14)
    engine = AdaptiveProtocolTuner()
    for score in (80.0, 82.0, 84.0):
        engine.record_session(_record(owner, "p", score, hour=hour, parameters={"intensity": 0.6}))
    profile = engine.get_profile(owner)
    previous = profile.afternoon_eff
    assert previous == pytest.approx(0.5871)
    assert (
        f"Afternoon response multiplier {previous:.2f} applied to prediction"
        in engine.optimize(owner, "p").rationale
    )
    set_local_hour(owner, hour, 21)
    engine.record_session(_record(owner, "p", 90.0, hour=hour, parameters={"intensity": 0.6}))
    assert profile.sessions_analyzed == 4
    assert profile.afternoon_eff == 0.5
    assert profile.evening_eff == pytest.approx(previous + 0.1 * (0.9 - previous))
    prediction = engine.optimize(owner, "p")
    assert (
        f"Evening response multiplier {profile.evening_eff:.2f} applied to prediction"
        in prediction.rationale
    )
    assert prediction.predicted_effectiveness == pytest.approx(round(90 * profile.evening_eff, 1))
