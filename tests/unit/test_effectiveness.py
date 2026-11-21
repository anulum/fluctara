# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Effectiveness
"""Tests for the objective effectiveness scoring engine.

Covers the composite session score across default and goal-specific weights
with the unknown-goal fallback, every band of the level table, the three
recommendation triggers, each metric function including the zero-baseline HRV
and stress short-circuits and the coherence-peak bonus, the neural efficiency
index with its zero-denominator and saturation guards, and the Rust
delegation contract for ``score_session``, ``_hrv_improvement``,
``_stress_reduction`` and ``neural_efficiency`` exercised by injecting stand-in
kernels (the module runs the NumPy path because ``fluctara_engine`` ships no
``py_score_effectiveness`` family). A wall-clock budget guards the scorer.
"""

from __future__ import annotations

import importlib
import math
import sys
import time
from typing import Any

import pytest

import fluctara.intelligence.effectiveness as eff
from fluctara.intelligence.effectiveness import (
    BiometricBaseline,
    EffectivenessScore,
    SessionMeasurements,
    neural_efficiency,
    score_session,
)
from tests.unit._perf_budget import perf_budget

#: The implementations this process can run: the Python floor always, and the
#: compiled kernels when the engine is installed, as on CI's coverage shards.
IMPLEMENTATIONS = ["python", *(["native"] if eff._HAS_RUST else [])]


@pytest.fixture(autouse=True, params=IMPLEMENTATIONS)
def implementation(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    """Run every test against each implementation of the scoring kernels."""
    if request.param == "python":
        monkeypatch.setattr(eff, "_HAS_RUST", False)
    return str(request.param)


_LEVELS = {"exceptional", "excellent", "good", "moderate", "minimal", "none"}
_METRIC_KEYS = {
    "hrv_improvement",
    "stress_reduction",
    "coherence_increase",
    "entrainment_quality",
    "relaxation_depth",
    "session_engagement",
}


def _strong() -> tuple[BiometricBaseline, SessionMeasurements]:
    """Baseline/measurement pair that scores at the top of every metric."""
    baseline = BiometricBaseline(hrv_rmssd=10, stress_index=1.0, alpha_power=10)
    measurements = SessionMeasurements(
        hrv_rmssd_avg=50,
        stress_index_avg=0.0,
        coherence_ratio_avg=1.0,
        coherence_peak=0.9,
        entrainment_ratio_avg=2.0,
        entrained_pct=100,
        alpha_power_avg=100,
        completion_pct=1.0,
        duration_s=1800,
        target_duration_s=1800,
    )
    return baseline, measurements


def _weak() -> tuple[BiometricBaseline, SessionMeasurements]:
    """Baseline/measurement pair that drives every metric to zero."""
    baseline = BiometricBaseline(hrv_rmssd=50, stress_index=0.5, alpha_power=10)
    measurements = SessionMeasurements(
        hrv_rmssd_avg=0.0,
        stress_index_avg=1.0,
        coherence_ratio_avg=0.0,
        coherence_peak=0.0,
        entrainment_ratio_avg=0.0,
        entrained_pct=0.0,
        alpha_power_avg=0.0,
        completion_pct=0.0,
        pause_count=10,
        duration_s=10,
        target_duration_s=1800,
    )
    return baseline, measurements


class TestScoreSession:
    def test_default_weights_shape(self) -> None:
        baseline, measurements = _strong()
        result = score_session(baseline, measurements)
        assert isinstance(result, EffectivenessScore)
        assert 0 <= result.total <= 100
        assert result.level in _LEVELS
        assert set(result.metrics) == _METRIC_KEYS

    def test_goal_specific_weights_differ_from_default(self) -> None:
        # A measurement profile strong in engagement but weak in HRV scores
        # differently under the focus goal (engagement 0.25, HRV 0.10) than
        # under the default weights — proving the GOAL_WEIGHTS branch is taken.
        baseline = BiometricBaseline(hrv_rmssd=80, stress_index=0.5)
        measurements = SessionMeasurements(
            hrv_rmssd_avg=40,  # HRV halved → low hrv_improvement
            entrainment_ratio_avg=2.0,
            entrained_pct=100,
            completion_pct=1.0,
            duration_s=1800,
            target_duration_s=1800,
        )
        focus = score_session(baseline, measurements, goal="focus")
        default = score_session(baseline, measurements)
        assert focus.total != default.total

    def test_unknown_goal_falls_back_to_default(self) -> None:
        baseline, measurements = _strong()
        unknown = score_session(baseline, measurements, goal="no_such_goal")
        default = score_session(baseline, measurements)
        assert unknown.total == default.total

    def test_level_exceptional(self) -> None:
        baseline, measurements = _strong()
        result = score_session(baseline, measurements)
        assert result.total >= 90
        assert result.level == "exceptional"

    def test_level_none_when_all_metrics_zero(self) -> None:
        baseline, measurements = _weak()
        result = score_session(baseline, measurements)
        assert result.total == 0.0
        assert result.level == "none"

    def test_level_moderate_band(self) -> None:
        # Neutral HRV/stress with moderate coherence, entrainment and
        # engagement lands the total in the 50–69 moderate band.
        baseline = BiometricBaseline(hrv_rmssd=0, stress_index=0.5, alpha_power=0)
        measurements = SessionMeasurements(
            stress_index_avg=0.5,  # no change → 50
            coherence_ratio_avg=0.7,
            entrainment_ratio_avg=1.0,
            completion_pct=0.7,
        )
        result = score_session(baseline, measurements)
        assert 50 <= result.total < 70
        assert result.level == "moderate"


class TestRecommendations:
    def test_low_hrv_recommendation(self) -> None:
        baseline = BiometricBaseline(hrv_rmssd=50)
        measurements = SessionMeasurements(
            hrv_rmssd_avg=20, completion_pct=0.5, duration_s=100, target_duration_s=1800
        )
        result = score_session(baseline, measurements)
        assert any("HRV" in rec for rec in result.recommendations)

    def test_low_entrainment_recommendation(self) -> None:
        baseline, measurements = _weak()
        result = score_session(baseline, measurements)
        assert any("entrainment" in rec for rec in result.recommendations)

    def test_low_engagement_recommendation(self) -> None:
        baseline = BiometricBaseline()
        measurements = SessionMeasurements(
            completion_pct=0.4, pause_count=5, duration_s=100, target_duration_s=1800
        )
        result = score_session(baseline, measurements)
        assert any("Complete" in rec for rec in result.recommendations)

    def test_no_recommendations_when_strong(self) -> None:
        baseline, measurements = _strong()
        result = score_session(baseline, measurements)
        assert result.recommendations == []


class TestHrvImprovement:
    def test_zero_baseline_returns_neutral(self) -> None:
        baseline = BiometricBaseline(hrv_rmssd=0.0)
        measurements = SessionMeasurements(hrv_rmssd_avg=50)
        assert eff._hrv_improvement(baseline, measurements) == 50.0

    def test_increase_scores_above_neutral(self) -> None:
        baseline = BiometricBaseline(hrv_rmssd=40)
        measurements = SessionMeasurements(hrv_rmssd_avg=48)
        assert eff._hrv_improvement(baseline, measurements) > 50.0

    def test_decrease_scores_below_neutral(self) -> None:
        baseline = BiometricBaseline(hrv_rmssd=40)
        measurements = SessionMeasurements(hrv_rmssd_avg=32)
        assert eff._hrv_improvement(baseline, measurements) < 50.0

    def test_clamped_to_unit_range(self) -> None:
        baseline = BiometricBaseline(hrv_rmssd=1)
        measurements = SessionMeasurements(hrv_rmssd_avg=1000)
        assert eff._hrv_improvement(baseline, measurements) == 100.0


class TestStressReduction:
    def test_zero_baseline_returns_neutral(self) -> None:
        baseline = BiometricBaseline(stress_index=0.0)
        measurements = SessionMeasurements(stress_index_avg=0.2)
        assert eff._stress_reduction(baseline, measurements) == 50.0

    def test_reduction_scores_above_neutral(self) -> None:
        baseline = BiometricBaseline(stress_index=0.6)
        measurements = SessionMeasurements(stress_index_avg=0.3)
        assert eff._stress_reduction(baseline, measurements) > 50.0

    def test_increase_scores_below_neutral(self) -> None:
        baseline = BiometricBaseline(stress_index=0.4)
        measurements = SessionMeasurements(stress_index_avg=0.8)
        assert eff._stress_reduction(baseline, measurements) < 50.0


class TestCoherenceIncrease:
    def test_peak_bonus_applied(self) -> None:
        baseline = BiometricBaseline()
        with_peak = SessionMeasurements(coherence_ratio_avg=0.8, coherence_peak=0.9)
        without_peak = SessionMeasurements(coherence_ratio_avg=0.8, coherence_peak=0.5)
        assert eff._coherence_increase(baseline, with_peak) == 90.0
        assert eff._coherence_increase(baseline, without_peak) == 80.0

    def test_clamped_at_hundred(self) -> None:
        baseline = BiometricBaseline()
        measurements = SessionMeasurements(coherence_ratio_avg=1.0, coherence_peak=0.9)
        assert eff._coherence_increase(baseline, measurements) == 100.0


class TestEntrainmentQuality:
    def test_combines_ratio_and_pct(self) -> None:
        measurements = SessionMeasurements(entrainment_ratio_avg=1.0, entrained_pct=40)
        assert eff._entrainment_quality(measurements) == 70.0

    def test_clamped_at_hundred(self) -> None:
        measurements = SessionMeasurements(entrainment_ratio_avg=3.0, entrained_pct=100)
        assert eff._entrainment_quality(measurements) == 100.0


class TestRelaxationDepth:
    def test_zero_alpha_baseline_is_neutral(self) -> None:
        baseline = BiometricBaseline(alpha_power=0.0)
        measurements = SessionMeasurements(alpha_power_avg=50)
        assert eff._relaxation_depth(baseline, measurements) == 50.0

    def test_alpha_increase_above_neutral(self) -> None:
        baseline = BiometricBaseline(alpha_power=10)
        measurements = SessionMeasurements(alpha_power_avg=20)
        assert eff._relaxation_depth(baseline, measurements) > 50.0


class TestEngagement:
    def test_pause_penalty(self) -> None:
        clean = SessionMeasurements(completion_pct=1.0, pause_count=0)
        paused = SessionMeasurements(completion_pct=1.0, pause_count=4)
        assert eff._engagement(clean) == 100.0
        assert eff._engagement(paused) == 80.0

    def test_short_duration_penalty(self) -> None:
        full = SessionMeasurements(completion_pct=1.0, duration_s=1800, target_duration_s=1800)
        short = SessionMeasurements(completion_pct=1.0, duration_s=600, target_duration_s=1800)
        assert eff._engagement(full) == 100.0
        assert eff._engagement(short) == 85.0


class TestNeuralEfficiency:
    def test_normal_value(self) -> None:
        value = neural_efficiency(80.0, 0.5, 600.0)
        assert 0.0 < value <= 100.0

    def test_zero_power_returns_zero(self) -> None:
        assert neural_efficiency(80.0, 0.0, 600.0) == 0.0

    def test_saturates_at_hundred(self) -> None:
        # Tiny power and short duration push the ratio past the cap.
        assert neural_efficiency(100.0, 1e-6, 60.0) == 100.0


class TestRustDelegation:
    """The NumPy path runs in this build; injecting stand-in kernels and
    forcing ``_HAS_RUST`` pins the delegation contract each function honours."""

    def test_score_session_delegates_to_rust(self, monkeypatch: pytest.MonkeyPatch) -> None:
        captured: dict[str, list[float]] = {}

        def fake_score(metrics: Any, weights: Any) -> Any:
            captured["metrics"] = list(metrics)
            captured["weights"] = list(weights)
            return 77.0

        monkeypatch.setattr(eff, "_rust_hrv", lambda base, avg: 60.0, raising=False)
        monkeypatch.setattr(eff, "_rust_stress", lambda base, avg: 55.0, raising=False)
        monkeypatch.setattr(eff, "_rust_score", fake_score, raising=False)
        monkeypatch.setattr(eff, "_HAS_RUST", True)

        baseline = BiometricBaseline(hrv_rmssd=40, stress_index=0.6)
        measurements = SessionMeasurements(
            hrv_rmssd_avg=50, stress_index_avg=0.4, coherence_ratio_avg=0.5
        )
        result = score_session(baseline, measurements)

        assert result.total == 77.0
        assert result.level == "good"
        # Canonical metric order: HRV and stress come from the stand-in kernels.
        assert captured["metrics"][0] == 60.0
        assert captured["metrics"][1] == 55.0
        assert len(captured["weights"]) == 6

    def test_hrv_improvement_delegates_to_rust(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(eff, "_rust_hrv", lambda base, avg: 88.0, raising=False)
        monkeypatch.setattr(eff, "_HAS_RUST", True)
        result = eff._hrv_improvement(
            BiometricBaseline(hrv_rmssd=40), SessionMeasurements(hrv_rmssd_avg=50)
        )
        assert result == 88.0

    def test_stress_reduction_delegates_to_rust(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(eff, "_rust_stress", lambda base, avg: 66.0, raising=False)
        monkeypatch.setattr(eff, "_HAS_RUST", True)
        result = eff._stress_reduction(
            BiometricBaseline(stress_index=0.6), SessionMeasurements(stress_index_avg=0.3)
        )
        assert result == 66.0

    def test_neural_efficiency_delegates_to_rust(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(eff, "_rust_nei", lambda evs, power, dur: 42.0, raising=False)
        monkeypatch.setattr(eff, "_HAS_RUST", True)
        assert neural_efficiency(80.0, 0.5, 600.0) == 42.0


class TestPerformance:
    def test_score_session_throughput(self) -> None:
        baseline, measurements = _strong()
        start = time.perf_counter()
        for _ in range(2000):
            score_session(baseline, measurements, goal="focus")
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(3.0), f"2000 scorings took {elapsed:.3f}s"


def test_without_the_engine_scoring_selects_the_python_floor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An absent engine is detected at import and every kernel falls back to Python."""
    with monkeypatch.context() as isolated:
        isolated.setitem(sys.modules, "fluctara_engine", None)
        assert importlib.reload(eff)._HAS_RUST is False
    assert importlib.reload(eff)._HAS_RUST is ("native" in IMPLEMENTATIONS)


if "native" in IMPLEMENTATIONS:

    def test_the_python_floor_and_the_engine_agree(monkeypatch: pytest.MonkeyPatch) -> None:
        """Both implementations score the same sessions and efficiencies identically."""
        pairs = [_strong(), _weak()]
        pairs.append(
            (
                eff.BiometricBaseline(hrv_rmssd=0.0, stress_index=0.0, alpha_power=0.0),
                eff.SessionMeasurements(hrv_rmssd_avg=30.0, stress_index_avg=0.4),
            )
        )
        pairs.append(
            (
                eff.BiometricBaseline(hrv_rmssd=42.0, stress_index=0.7, alpha_power=8.0),
                eff.SessionMeasurements(
                    hrv_rmssd_avg=47.5,
                    stress_index_avg=0.55,
                    coherence_ratio_avg=0.6,
                    entrainment_ratio_avg=1.1,
                    entrained_pct=62.0,
                    alpha_power_avg=9.5,
                    completion_pct=0.9,
                    pause_count=1,
                    duration_s=1500,
                    target_duration_s=1800,
                ),
            )
        )
        goals = [None, *sorted(eff.GOAL_WEIGHTS)]
        efficiencies = [
            (80.0, 0.5, 600.0),
            (10.0, 0.0, 600.0),
            (95.0, 1e-9, 1.0),
            (40.0, 0.2, 1200.0),
        ]

        def run() -> list[object]:
            results: list[object] = []
            for baseline, measurements in pairs:
                for goal in goals:
                    score = eff.score_session(baseline, measurements, goal)
                    results.append((score.total, score.level, score.metrics, score.recommendations))
            results.extend(neural_efficiency(*case) for case in efficiencies)
            return results

        monkeypatch.setattr(eff, "_HAS_RUST", True)
        native = run()
        monkeypatch.setattr(eff, "_HAS_RUST", False)
        assert run() == native


@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
@pytest.mark.parametrize(
    ("record", "field"),
    [
        ("baseline", "hrv_rmssd"),
        ("baseline", "alpha_power"),
        ("measurements", "hrv_rmssd_avg"),
        ("measurements", "completion_pct"),
    ],
)
def test_a_non_finite_value_is_refused_instead_of_scored(
    record: str, field: str, value: float
) -> None:
    """A nan used to score 100 on the floor and nan on the engine; now both refuse it."""
    baseline, measurements = _strong()
    target = baseline if record == "baseline" else measurements
    setattr(target, field, value)
    with pytest.raises(ValueError, match=rf"effectiveness: {record}\.{field} must be finite"):
        score_session(baseline, measurements)


@pytest.mark.parametrize(
    "case", [(math.nan, 0.5, 600.0), (80.0, math.inf, 600.0), (80.0, 0.5, -math.inf)]
)
def test_neural_efficiency_refuses_non_finite_arguments(case: tuple[float, float, float]) -> None:
    """A nan efficiency used to clamp to 100 on the floor."""
    with pytest.raises(ValueError, match="neural efficiency: arguments must be finite"):
        neural_efficiency(*case)
