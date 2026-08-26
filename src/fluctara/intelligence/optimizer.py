# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Optimizer
"""Protocol optimiser — UCB acquisition + Q-table hybrid for parameter tuning.

Bayesian-like optimisation via Upper Confidence Bound (UCB1) on discretised
parameter space. Q-learning (α=0.1, γ=0.95) for real-time session adaptation.

Rust path: suggest → py_ucb1_select, Q-update → py_q_update.
"""

from __future__ import annotations

import math
import random
from collections import defaultdict, deque
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

try:
    from fluctara_engine import py_q_update as _rust_q
    from fluctara_engine import py_ucb1_select as _rust_ucb1

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False

import numpy as np
import numpy.typing as npt

LEARNING_RATE = 0.1
DISCOUNT = 0.95
EXPLORATION = 0.2
STATE_BINS = 10


class OptimizationGoal(StrEnum):
    MAXIMIZE_ENTRAINMENT = "maximize_entrainment"
    MAXIMIZE_COHERENCE = "maximize_coherence"
    MINIMIZE_TIME = "minimize_time"
    DEEP_STATE = "deep_state"
    QUICK_RECOVERY = "quick_recovery"


# Adjustable protocol parameters with ranges
PARAM_RANGES: dict[str, tuple[float, float]] = {
    "beat_frequency": (0.5, 40.0),
    "carrier_frequency": (80.0, 500.0),
    "modulation_depth": (0.2, 1.0),
    "volume": (0.3, 1.0),
    "visual_intensity": (0.0, 1.0),
    "haptic_intensity": (0.0, 1.0),
    "ramp_seconds": (5.0, 60.0),
    "session_duration_min": (5.0, 60.0),
}


@dataclass
class UserProfile:
    user_id: str
    modality_scores: dict[str, float] = field(
        default_factory=lambda: {
            "binaural": 0.5,
            "isochronic": 0.5,
            "visual": 0.5,
            "haptic": 0.5,
            "neurofeedback": 0.5,
        }
    )
    preferred_intensity: float = 0.7
    session_count: int = 0
    best_score: float = 0.0
    best_params: dict[str, float] = field(default_factory=dict)


@dataclass
class OptimizationResult:
    params: dict[str, float]
    confidence: float
    rationale: str


class UCBOptimizer:
    """Upper Confidence Bound over discretized parameter space."""

    def __init__(self, n_candidates: int = 100):
        self._n = n_candidates
        self._counts: dict[int, int] = defaultdict(int)
        self._rewards: dict[int, float] = defaultdict(float)
        self._total = 0
        self._pending: deque[int] = deque()
        # Honest phase of the last suggestion: "exploration" while still
        # gathering outcomes (random / unvisited arms) vs "ucb" once every arm
        # has data and the upper-confidence-bound acquisition drives the choice.
        self.last_phase = "exploration"

    def suggest(self) -> dict[str, float]:
        self._total += 1
        if self._total <= self._n:
            self.last_phase = "exploration"
            params = _random_params()
            self._pending.append(_params_to_index(params, self._n))
            return params

        # Check for unvisited arms first
        for i in range(self._n):
            if self._counts[i] == 0:
                self.last_phase = "exploration"
                self._pending.append(i)
                return _indexed_params(i, self._n)

        self.last_phase = "ucb"
        if _HAS_RUST:
            arms = [(self._rewards[i] / self._counts[i], self._counts[i]) for i in range(self._n)]
            best_idx = _rust_ucb1(arms, self._total)
        else:
            best_ucb, best_idx = -1.0, 0
            for i in range(self._n):
                avg = self._rewards[i] / self._counts[i]
                ucb = avg + math.sqrt(2 * math.log(self._total) / self._counts[i])
                if ucb > best_ucb:
                    best_ucb, best_idx = ucb, i
        self._pending.append(best_idx)
        return _indexed_params(best_idx, self._n)

    def update(self, params: dict[str, float], reward: float) -> None:
        """Attribute ``reward`` to the oldest outstanding suggestion."""

        # The caller may transform or round the delivered parameters after the
        # arm is selected (ProtocolOptimizer applies user intensity). Attribute
        # outcomes to the actual suggested arm, in request order, rather than
        # hashing the transformed response into a different arm.
        idx = self._pending.popleft() if self._pending else _params_to_index(params, self._n)
        self._counts[idx] += 1
        self._rewards[idx] += reward


class QTable:
    """Discretized Q-table for real-time session adaptation."""

    def __init__(self) -> None:
        self._q: dict[tuple[int, ...], dict[int, float]] = defaultdict(lambda: defaultdict(float))

    def get_action(self, state: npt.NDArray[np.floating[Any]]) -> dict[str, float]:
        s = _discretize(state)
        if random.random() < EXPLORATION:
            return _random_params()
        actions = self._q[s]
        if not actions:
            return _random_params()
        best_a = max(actions, key=lambda k: actions[k])
        return _indexed_params(best_a, STATE_BINS**2)

    def update(
        self,
        state: npt.NDArray[np.floating[Any]],
        action: dict[str, float],
        reward: float,
        next_state: npt.NDArray[np.floating[Any]],
    ) -> None:
        s = _discretize(state)
        a = _params_to_index(action, STATE_BINS**2)
        ns = _discretize(next_state)
        max_q_next = max(self._q[ns].values()) if self._q[ns] else 0.0
        if _HAS_RUST:
            self._q[s][a] = float(
                _rust_q(self._q[s][a], reward, max_q_next, LEARNING_RATE, DISCOUNT)
            )
        else:
            self._q[s][a] += LEARNING_RATE * (reward + DISCOUNT * max_q_next - self._q[s][a])


class ProtocolOptimizer:
    def __init__(self) -> None:
        self._profiles: dict[str, UserProfile] = {}
        self._ucb: dict[str, UCBOptimizer] = {}
        self._qtable = QTable()

    def get_profile(self, user_id: str) -> UserProfile:
        if user_id not in self._profiles:
            self._profiles[user_id] = UserProfile(user_id=user_id)
        return self._profiles[user_id]

    def optimize(self, user_id: str, goal: OptimizationGoal) -> OptimizationResult:
        """Suggest optimized protocol parameters via UCB."""
        key = f"{user_id}:{goal.value}"
        if key not in self._ucb:
            self._ucb[key] = UCBOptimizer()
        profile = self.get_profile(user_id)
        optimizer = self._ucb[key]
        params = optimizer.suggest()
        params["modulation_depth"] *= profile.preferred_intensity
        confidence = min(0.95, 0.3 + 0.05 * profile.session_count)
        if optimizer.last_phase == "ucb":
            rationale = (
                f"UCB1-optimised for {goal.value} over {profile.session_count} prior sessions"
            )
        else:
            rationale = (
                f"Exploring {goal.value} (cold-start): randomised proposal while gathering "
                f"outcomes, {profile.session_count} prior sessions so far"
            )
        return OptimizationResult(
            params={k: round(v, 3) for k, v in params.items()},
            confidence=round(confidence, 3),
            rationale=rationale,
        )

    def adapt_realtime(self, biometric_state: npt.NDArray[np.floating[Any]]) -> dict[str, float]:
        """Q-table action for mid-session adaptation."""
        return self._qtable.get_action(biometric_state)

    def record_outcome(
        self,
        user_id: str,
        goal: OptimizationGoal,
        params: dict[str, float],
        reward: float,
        biometric_state: npt.NDArray[np.floating[Any]] | None = None,
        next_state: npt.NDArray[np.floating[Any]] | None = None,
    ) -> None:
        key = f"{user_id}:{goal.value}"
        profile = self.get_profile(user_id)
        if key in self._ucb:
            self._ucb[key].update(params, reward)
        if biometric_state is not None and next_state is not None:
            self._qtable.update(biometric_state, params, reward, next_state)
        profile.session_count += 1
        if reward > profile.best_score:
            profile.best_score = reward
            profile.best_params = dict(params)
        profile.preferred_intensity += LEARNING_RATE * (
            params.get("modulation_depth", 0.7) - profile.preferred_intensity
        )


def _random_params() -> dict[str, float]:
    return {k: random.uniform(lo, hi) for k, (lo, hi) in PARAM_RANGES.items()}


def _indexed_params(idx: int, n: int) -> dict[str, float]:
    t = idx / max(n - 1, 1)
    return {k: lo + t * (hi - lo) for k, (lo, hi) in PARAM_RANGES.items()}


def _params_to_index(params: dict[str, float], n: int) -> int:
    keys = sorted(PARAM_RANGES.keys())
    total = 0.0
    for k in keys:
        lo, hi = PARAM_RANGES[k]
        total += (params.get(k, lo) - lo) / max(hi - lo, 1e-6)
    return int(total / len(keys) * (n - 1)) % n


def _discretize(state: npt.NDArray[np.floating[Any]]) -> tuple[int, ...]:
    return tuple(int(min(STATE_BINS - 1, max(0, v * STATE_BINS))) for v in state[:8])
