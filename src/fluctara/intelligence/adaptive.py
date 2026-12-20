# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Entrainment Optimizer
"""Entrainment optimizer: Bayesian optimisation of entrainment parameters.

Rust path: _predict → py_inv_distance_predict, _ucb → py_ucb_score,
_distance → py_normalised_distance.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fluctara_engine import py_inv_distance_predict as _rust_idp
    from fluctara_engine import py_normalised_distance as _rust_dist
    from fluctara_engine import py_ucb_score as _rust_ucb
else:
    try:
        from fluctara_engine import py_inv_distance_predict as _rust_idp
        from fluctara_engine import py_normalised_distance as _rust_dist
        from fluctara_engine import py_ucb_score as _rust_ucb
    except ImportError:
        _rust_idp = None
        _rust_dist = None
        _rust_ucb = None

_HAS_RUST = _rust_idp is not None


class OptimizationGoal(StrEnum):
    """What a session's score rewards; ``QUICK_RECOVERY`` scores average entrainment."""

    MAXIMIZE_ENTRAINMENT = "maximize_entrainment"
    MINIMIZE_TIME = "minimize_time"
    MAXIMIZE_COHERENCE = "maximize_coherence"
    BALANCE_COMFORT = "balance_comfort"
    DEEP_STATE = "deep_state"
    QUICK_RECOVERY = "quick_recovery"


@dataclass
class SessionRecord:
    """A finished session's parameters and outcomes, scored by the optimizer's goal."""

    params: dict[str, float]
    peak_entrainment: float = 0.0
    avg_entrainment: float = 0.0
    peak_coherence: float = 0.0
    user_rating: float = 0.0
    user_comfort: float = 0.0
    duration_min: float = 0.0


@dataclass
class Suggestion:
    """Suggested parameters with the predicted score, a confidence and the reasoning."""

    params: dict[str, float]
    predicted_score: float
    confidence: float
    rationale: str


class BayesianOptimizer:
    """UCB-based parameter optimizer with inverse-distance weighting."""

    def __init__(self, param_bounds: dict[str, tuple[float, float]]):
        """Optimise the parameters named in ``param_bounds`` within their ``(low, high)`` ranges."""
        self._bounds = param_bounds
        self._observations: list[tuple[dict[str, float], float]] = []
        self._best_params: dict[str, float] | None = None
        self._best_score: float = float("-inf")

    @property
    def observation_count(self) -> int:
        """Number of observations recorded."""
        return len(self._observations)

    @property
    def best(self) -> tuple[dict[str, float] | None, float]:
        """The best parameters seen and their score (``None`` and −inf before any)."""
        return self._best_params, self._best_score

    def add_observation(self, params: dict[str, float], score: float) -> None:
        """Record parameters and their score, keeping the best seen."""
        self._observations.append((params, score))
        if score > self._best_score:
            self._best_score = score
            self._best_params = dict(params)

    def suggest(self, exploration: float = 0.2) -> Suggestion:
        """Suggest parameters: random under 5 observations, else the best UCB of 50 random draws."""
        if len(self._observations) < 5:
            params = self._random_sample()
            return Suggestion(params, 0.0, 0.0, "exploration (insufficient data)")

        best_ucb = float("-inf")
        best_candidate = self._random_sample()
        for _ in range(50):
            candidate = self._random_sample()
            ucb = self._ucb(candidate, exploration)
            if ucb > best_ucb:
                best_ucb = ucb
                best_candidate = candidate

        mean, var = self._predict(best_candidate)
        confidence = 1.0 / (1.0 + var)
        rationale = f"UCB={best_ucb:.3f}, mean={mean:.3f}, var={var:.3f}"
        return Suggestion(best_candidate, mean, round(confidence, 3), rationale)

    def _random_sample(self) -> dict[str, float]:
        return {k: random.uniform(lo, hi) for k, (lo, hi) in self._bounds.items()}

    def _predict(self, candidate: dict[str, float]) -> tuple[float, float]:
        if _HAS_RUST:
            obs = [(self._distance(candidate, p), s) for p, s in self._observations]
            m, v = _rust_idp(obs)
            return float(m), float(v)
        weights = []
        scores = []
        for params, score in self._observations:
            dist = self._distance(candidate, params)
            weights.append(1.0 / (dist + 0.1))
            scores.append(score)
        total_w = sum(weights)
        mean = sum(w * s for w, s in zip(weights, scores, strict=False)) / total_w
        var = sum(w * (s - mean) ** 2 for w, s in zip(weights, scores, strict=False)) / total_w
        return mean, var

    def _ucb(self, candidate: dict[str, float], exploration: float) -> float:
        mean, var = self._predict(candidate)
        if _HAS_RUST:
            # py_ucb_score(mean, exploration, variance, eps); eps matches the floor.
            return float(_rust_ucb(mean, exploration, var, 0.01))
        return mean + exploration * math.sqrt(var + 0.01)

    def _distance(self, a: dict[str, float], b: dict[str, float]) -> float:
        if _HAS_RUST:
            keys = list(a.keys())
            # Pass the real span. Clamping it to a minimum of one here — which
            # the pure-Python branch below does not do — under-normalised every
            # dimension narrower than 1.0, so `intensity` (0.8) and
            # `noise_ratio` (0.5) measured shorter distances with the compiled
            # extension than without it. The extension floors a degenerate span
            # itself, so the clamp bought nothing and cost agreement.
            spans = [self._bounds[k][1] - self._bounds[k][0] for k in keys]
            return float(_rust_dist([a[k] for k in keys], [b.get(k, 0.0) for k in keys], spans))
        total = 0.0
        for k in a:
            lo, hi = self._bounds[k]
            span = hi - lo if hi > lo else 1.0
            diff = (a[k] - b.get(k, 0.0)) / span
            total += diff * diff
        return math.sqrt(total)


class EntrainmentOptimizer:
    """Wraps BayesianOptimizer with entrainment-specific parameter bounds."""

    DEFAULT_BOUNDS: dict[str, tuple[float, float]] = {
        "beat_hz": (0.5, 40.0),
        "carrier_hz": (100.0, 1000.0),
        "intensity": (0.1, 0.9),
        "duration_min": (10.0, 60.0),
        "noise_ratio": (0.0, 0.5),
    }

    def __init__(self, goal: OptimizationGoal = OptimizationGoal.MAXIMIZE_ENTRAINMENT):
        """Optimise for ``goal`` within the default entrainment bounds."""
        self._goal = goal
        self._optimizer = BayesianOptimizer(self.DEFAULT_BOUNDS)
        self._history: list[SessionRecord] = []

    @property
    def goal(self) -> OptimizationGoal:
        """The goal sessions are scored by."""
        return self._goal

    @property
    def sessions_analyzed(self) -> int:
        """Number of sessions recorded."""
        return len(self._history)

    def record_session(self, record: SessionRecord) -> None:
        """Score a finished session by the goal and add it as an observation."""
        self._history.append(record)
        score = self._score(record)
        self._optimizer.add_observation(record.params, score)

    def suggest_next(self, exploration: float = 0.2) -> Suggestion:
        """Suggest the next session's parameters."""
        return self._optimizer.suggest(exploration)

    def get_best(self) -> tuple[dict[str, float] | None, float]:
        """Return the best parameters seen and their score."""
        return self._optimizer.best

    def _score(self, record: SessionRecord) -> float:
        if self._goal == OptimizationGoal.MAXIMIZE_ENTRAINMENT:
            return record.peak_entrainment * 0.6 + record.avg_entrainment * 0.4
        if self._goal == OptimizationGoal.MAXIMIZE_COHERENCE:
            return record.peak_coherence
        if self._goal == OptimizationGoal.BALANCE_COMFORT:
            return record.avg_entrainment * 0.5 + record.user_comfort * 0.5
        if self._goal == OptimizationGoal.MINIMIZE_TIME:
            eff = record.avg_entrainment / max(record.duration_min, 1.0)
            return eff * 100.0
        if self._goal == OptimizationGoal.DEEP_STATE:
            return record.peak_entrainment * 0.8 + record.peak_coherence * 0.2
        return record.avg_entrainment
