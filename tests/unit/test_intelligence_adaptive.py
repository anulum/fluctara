# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Entrainment Optimizer

from __future__ import annotations

import time
from typing import Any

import pytest

from fluctara.intelligence import adaptive as adaptive_module
from fluctara.intelligence.adaptive import (
    BayesianOptimizer,
    EntrainmentOptimizer,
    OptimizationGoal,
    SessionRecord,
)
from tests.unit._optional import must
from tests.unit._perf_budget import perf_budget


def test_optimizer_random_before_threshold() -> None:
    opt = BayesianOptimizer({"x": (0.0, 1.0), "y": (0.0, 1.0)})
    s = opt.suggest()
    assert s.rationale == "exploration (insufficient data)"
    assert 0.0 <= s.params["x"] <= 1.0


def test_optimizer_tracks_best() -> None:
    opt = BayesianOptimizer({"x": (0.0, 10.0)})
    opt.add_observation({"x": 3.0}, 0.5)
    opt.add_observation({"x": 7.0}, 0.9)
    best_params, best_score = opt.best
    assert best_score == 0.9
    assert must(best_params)["x"] == 7.0


def test_optimizer_suggest_after_threshold() -> None:
    opt = BayesianOptimizer({"x": (0.0, 10.0)})
    for i in range(6):
        opt.add_observation({"x": float(i)}, float(i) / 10.0)
    s = opt.suggest(exploration=0.3)
    assert "UCB" in s.rationale
    assert s.confidence > 0


def test_adaptive_engine_record() -> None:
    eng = EntrainmentOptimizer(OptimizationGoal.MAXIMIZE_ENTRAINMENT)
    rec = SessionRecord(
        params={
            "beat_hz": 10.0,
            "carrier_hz": 300.0,
            "intensity": 0.7,
            "duration_min": 30.0,
            "noise_ratio": 0.2,
        },
        peak_entrainment=0.85,
        avg_entrainment=0.72,
    )
    eng.record_session(rec)
    assert eng.sessions_analyzed == 1


def test_adaptive_engine_suggest() -> None:
    eng = EntrainmentOptimizer(OptimizationGoal.MAXIMIZE_COHERENCE)
    for i in range(6):
        rec = SessionRecord(
            params={
                "beat_hz": 5.0 + i,
                "carrier_hz": 250.0 + i * 10,
                "intensity": 0.5 + i * 0.05,
                "duration_min": 20.0 + i,
                "noise_ratio": 0.1 + i * 0.02,
            },
            peak_coherence=0.3 + i * 0.1,
        )
        eng.record_session(rec)
    s = eng.suggest_next()
    assert s.params is not None
    assert "beat_hz" in s.params


def test_goal_scoring_balance() -> None:
    eng = EntrainmentOptimizer(OptimizationGoal.BALANCE_COMFORT)
    rec = SessionRecord(
        params={
            "beat_hz": 10.0,
            "carrier_hz": 300.0,
            "intensity": 0.7,
            "duration_min": 30.0,
            "noise_ratio": 0.2,
        },
        avg_entrainment=0.8,
        user_comfort=0.9,
    )
    eng.record_session(rec)
    _, score = eng.get_best()
    assert score == 0.8 * 0.5 + 0.9 * 0.5


def test_goal_minimize_time() -> None:
    eng = EntrainmentOptimizer(OptimizationGoal.MINIMIZE_TIME)
    rec = SessionRecord(
        params={
            "beat_hz": 10.0,
            "carrier_hz": 300.0,
            "intensity": 0.7,
            "duration_min": 10.0,
            "noise_ratio": 0.2,
        },
        avg_entrainment=0.8,
        duration_min=10.0,
    )
    eng.record_session(rec)
    _, score = eng.get_best()
    assert score == (0.8 / 10.0) * 100.0


class TestIntelAdaptive:
    """Goal-specific scoring and post-exploration suggestion."""

    def test_maximize_coherence(self) -> None:
        eng = EntrainmentOptimizer(goal=OptimizationGoal.MAXIMIZE_COHERENCE)
        eng.record_session(
            SessionRecord(params={"beat_hz": 10}, peak_coherence=0.9, avg_entrainment=50)
        )
        assert eng.sessions_analyzed == 1

    def test_minimize_time(self) -> None:
        eng = EntrainmentOptimizer(goal=OptimizationGoal.MINIMIZE_TIME)
        eng.record_session(
            SessionRecord(params={"beat_hz": 10}, avg_entrainment=80, duration_min=20)
        )
        _, score = eng.get_best()
        assert score > 0

    def test_deep_state(self) -> None:
        eng = EntrainmentOptimizer(goal=OptimizationGoal.DEEP_STATE)
        eng.record_session(
            SessionRecord(params={"beat_hz": 10}, peak_entrainment=90, peak_coherence=0.8)
        )
        _, score = eng.get_best()
        assert score == 90 * 0.8 + 0.8 * 0.2

    def test_bayesian_suggest_with_data(self) -> None:
        opt = BayesianOptimizer({"x": (0, 1), "y": (0, 1)})
        for i in range(10):
            opt.add_observation({"x": i / 10, "y": i / 10}, float(i))
        suggestion = opt.suggest()
        assert suggestion.confidence > 0


class TestOptimizerInternals:
    """Optimizer properties, the no-improvement branch and the empty predict."""

    def test_observation_count(self) -> None:
        opt = BayesianOptimizer({"x": (0.0, 1.0)})
        assert opt.observation_count == 0
        opt.add_observation({"x": 0.5}, 1.0)
        opt.add_observation({"x": 0.3}, 0.2)
        assert opt.observation_count == 2

    def test_add_observation_no_improvement_keeps_best(self) -> None:
        opt = BayesianOptimizer({"x": (0.0, 10.0)})
        opt.add_observation({"x": 5.0}, 0.9)
        opt.add_observation({"x": 1.0}, 0.1)  # lower score must not displace best
        best_params, best_score = opt.best
        assert best_score == 0.9
        assert must(best_params)["x"] == 5.0

    def test_predict_empty_optimizer(self) -> None:
        opt = BayesianOptimizer({"x": (0.0, 1.0)})
        assert opt._predict({"x": 0.5}) == (0.0, 1.0)

    def test_suggest_after_threshold_returns_ucb(self) -> None:
        opt = BayesianOptimizer({"x": (0.0, 10.0), "y": (0.0, 100.0)})
        for i in range(8):
            opt.add_observation({"x": float(i), "y": float(i * 10)}, float(i) / 10.0)
        suggestion = opt.suggest(exploration=0.25)
        assert "UCB" in suggestion.rationale
        assert suggestion.confidence > 0


class TestRustDelegation:
    """The compute methods delegate to the Rust symbols when the engine exposes them.

    The shipped fluctara_engine does not export py_inv_distance_predict,
    py_ucb_score or py_normalised_distance, so adaptive._HAS_RUST is False at
    runtime and the NumPy fallback is the only live path. These tests inject
    stand-in symbols to pin the delegation contract for when those kernels land.
    """

    def _seed(self) -> Any:
        opt = BayesianOptimizer({"x": (0.0, 10.0), "y": (0.0, 100.0)})
        for p, s in (
            ({"x": 1.0, "y": 10.0}, 0.5),
            ({"x": 5.0, "y": 50.0}, 0.9),
            ({"x": 8.0, "y": 80.0}, 0.3),
        ):
            opt.add_observation(p, s)
        return opt

    def test_distance_delegates_to_rust(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(adaptive_module, "_HAS_RUST", True, raising=False)
        monkeypatch.setattr(adaptive_module, "_rust_dist", lambda a, b, spans: 1.23, raising=False)
        opt = self._seed()
        assert opt._distance({"x": 4.0, "y": 40.0}, {"x": 1.0, "y": 10.0}) == 1.23

    def test_predict_delegates_to_rust(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(adaptive_module, "_HAS_RUST", True, raising=False)
        monkeypatch.setattr(adaptive_module, "_rust_dist", lambda a, b, spans: 0.5, raising=False)
        monkeypatch.setattr(adaptive_module, "_rust_idp", lambda obs: (0.7, 0.2), raising=False)
        opt = self._seed()
        assert opt._predict({"x": 4.0, "y": 40.0}) == (0.7, 0.2)

    def test_ucb_delegates_to_rust(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(adaptive_module, "_HAS_RUST", True, raising=False)
        monkeypatch.setattr(adaptive_module, "_rust_dist", lambda a, b, spans: 0.5, raising=False)
        monkeypatch.setattr(adaptive_module, "_rust_idp", lambda obs: (0.7, 0.2), raising=False)
        monkeypatch.setattr(
            adaptive_module, "_rust_ucb", lambda mean, expl, var, eps: 9.9, raising=False
        )
        opt = self._seed()
        assert opt._ucb({"x": 4.0, "y": 40.0}, 0.2) == 9.9


class TestAdaptiveGoalsExtra:
    """The goal accessor and the quick-recovery default score path."""

    def test_goal_property(self) -> None:
        eng = EntrainmentOptimizer(OptimizationGoal.DEEP_STATE)
        assert eng.goal == OptimizationGoal.DEEP_STATE

    def test_quick_recovery_falls_through_to_average(self) -> None:
        eng = EntrainmentOptimizer(OptimizationGoal.QUICK_RECOVERY)
        eng.record_session(SessionRecord(params={"beat_hz": 10}, avg_entrainment=0.6))
        _, score = eng.get_best()
        assert score == 0.6


class TestAdaptivePerformance:
    """Session recording and suggestion run on each adaptation cycle."""

    _PARAMS = {
        "beat_hz": 10.0,
        "carrier_hz": 300.0,
        "intensity": 0.7,
        "duration_min": 30.0,
        "noise_ratio": 0.2,
    }

    def test_record_budget(self) -> None:
        # add_observation is O(1) per call; ingest must stay cheap at scale.
        eng = EntrainmentOptimizer()
        # Match the wall-clock contract used by perf_budget. process_time() is
        # not a stable cross-runner clock on the Python 3.13 Actions image.
        start = time.perf_counter()
        for _ in range(10_000):
            eng.record_session(SessionRecord(params=self._PARAMS, peak_entrainment=0.5))
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"record too slow: {elapsed:.3f}s"

    def test_suggest_budget(self) -> None:
        # suggest scans 50 candidates against the observation set; bound the set.
        eng = EntrainmentOptimizer()
        for i in range(30):
            eng.record_session(SessionRecord(params=self._PARAMS, peak_entrainment=0.5 + i * 0.01))
        start = time.perf_counter()
        for _ in range(50):
            eng.suggest_next()
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"suggest too slow: {elapsed:.3f}s"
