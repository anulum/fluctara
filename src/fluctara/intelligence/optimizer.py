# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Optimizer
"""Protocol optimiser — UCB acquisition + Q-table hybrid for parameter tuning.

UCB1 over a fixed set of arms spread through the whole 8-parameter box (a Halton
sequence, so every parameter varies independently). Q-learning (α=0.1, γ=0.95)
for real-time session adaptation, one table per account: an action is the binned
parameter set an account reported using, the table learns only from that
account's reported transitions (state, parameters, reward, next state), and an
adaptation answers ``no_learned_policy`` instead of a disguised random value
when the account has nothing learned for the state. No calibrated confidence
exists, so none is reported.

Rust path: suggest → py_ucb1_select, Q-update → py_q_update.
"""

from __future__ import annotations

import math
import random
from collections import defaultdict, deque
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    from fluctara_engine import py_q_update as _rust_q
    from fluctara_engine import py_ucb1_select as _rust_ucb1
else:
    try:
        from fluctara_engine import py_q_update as _rust_q
        from fluctara_engine import py_ucb1_select as _rust_ucb1
    except ImportError:
        _rust_q = None
        _rust_ucb1 = None

_HAS_RUST = _rust_q is not None

LEARNING_RATE = 0.1
DISCOUNT = 0.95
EXPLORATION = 0.2
STATE_BINS = 10


class OptimizationGoal(StrEnum):
    """The goal an optimiser instance is kept for; each goal has its own UCB state."""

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
    """A user's learned modality scores, preferred intensity, session count and best result."""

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
    """Suggested parameters and the reasoning; ``optimize`` leaves ``confidence`` ``None``."""

    params: dict[str, float]
    confidence: float | None
    rationale: str
    observed_sessions: int = 0


@dataclass
class AdaptDecision:
    """One real-time adaptation and what it rests on.

    ``basis`` is ``learned`` (the account's best learned action for this state),
    ``exploration`` (a random proposal, the ε-greedy share) or
    ``no_learned_policy`` (nothing learned for this state; ``action`` is None).
    """

    action: dict[str, float] | None
    basis: str


class UCBOptimizer:
    """Upper Confidence Bound over discretized parameter space."""

    def __init__(self, n_candidates: int = 100):
        """Spread ``n_candidates`` arms through the parameter box, none visited yet."""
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
        """Suggest parameters: random for the first ``n`` calls, then unvisited arms, then UCB1."""
        self._total += 1
        if self._total <= self._n:
            self.last_phase = "exploration"
            params = _random_params()
            self._pending.append(_nearest_arm(params, self._n))
            return params

        # Check for unvisited arms first
        for i in range(self._n):
            if self._counts[i] == 0:
                self.last_phase = "exploration"
                self._pending.append(i)
                return _arm_params(i)

        self.last_phase = "ucb"
        if _HAS_RUST:
            arms = [(self._rewards[i] / self._counts[i], self._counts[i]) for i in range(self._n)]
            best_idx = _rust_ucb1(arms, self._total)
        else:
            # The first of equal scores wins, as in the engine; any finite score beats the start.
            best_ucb, best_idx = -math.inf, 0
            for i in range(self._n):
                avg = self._rewards[i] / self._counts[i]
                ucb = avg + math.sqrt(2 * math.log(self._total) / self._counts[i])
                if ucb > best_ucb:
                    best_ucb, best_idx = ucb, i
        self._pending.append(best_idx)
        return _arm_params(best_idx)

    def update(self, params: dict[str, float], reward: float) -> None:
        """Attribute ``reward`` to the oldest outstanding suggestion."""
        # The caller may transform or round the delivered parameters after the
        # arm is selected (ProtocolOptimizer applies user intensity). Attribute
        # outcomes to the actual suggested arm, in request order, rather than
        # hashing the transformed response into a different arm.
        idx = self._pending.popleft() if self._pending else _nearest_arm(params, self._n)
        self._counts[idx] += 1
        self._rewards[idx] += reward


class QTable:
    """Discretized Q-table for one account's real-time session adaptation.

    An action is the binned parameter set the account reported using; the table
    keeps the last reported parameters of each binned action to answer with.
    """

    def __init__(self) -> None:
        """Start with an empty table."""
        self._q: dict[tuple[int, ...], dict[tuple[int, ...], float]] = defaultdict(
            lambda: defaultdict(float)
        )
        self._actions: dict[tuple[int, ...], dict[str, float]] = {}

    def decide(self, state: npt.NDArray[np.floating[Any]]) -> AdaptDecision:
        """ε-greedy over learned actions; nothing learned for the state is said plainly."""
        actions = self._q.get(_discretize(state))
        if not actions:
            return AdaptDecision(None, "no_learned_policy")
        if random.random() < EXPLORATION:
            return AdaptDecision(_random_params(), "exploration")
        best = max(actions, key=lambda key: actions[key])
        return AdaptDecision(dict(self._actions[best]), "learned")

    def update(
        self,
        state: npt.NDArray[np.floating[Any]],
        action: dict[str, float],
        reward: float,
        next_state: npt.NDArray[np.floating[Any]],
    ) -> None:
        """Apply one Q-learning step for ``action`` in ``state`` and keep its parameters."""
        s = _discretize(state)
        a = _action_key(action)
        ns = _discretize(next_state)
        self._actions[a] = {k: float(v) for k, v in action.items() if k in PARAM_RANGES}
        next_row = self._q.get(ns)
        max_q_next = max(next_row.values()) if next_row else 0.0
        if _HAS_RUST:
            self._q[s][a] = float(
                _rust_q(self._q[s][a], reward, max_q_next, LEARNING_RATE, DISCOUNT)
            )
        else:
            self._q[s][a] += LEARNING_RATE * (reward + DISCOUNT * max_q_next - self._q[s][a])


class ProtocolOptimizer:
    """Per-user protocol tuning: a UCB optimiser per goal and a Q-table for live adaptation."""

    def __init__(self) -> None:
        """Start with no profiles, optimisers or tables."""
        self._profiles: dict[str, UserProfile] = {}
        self._ucb: dict[str, UCBOptimizer] = {}
        self._qtables: dict[str, QTable] = {}

    def get_profile(self, user_id: str) -> UserProfile:
        """Return the user's profile, created with neutral scores on first use."""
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
            confidence=None,
            rationale=rationale,
            observed_sessions=profile.session_count,
        )

    def adapt_realtime(
        self, user_id: str, biometric_state: npt.NDArray[np.floating[Any]]
    ) -> AdaptDecision:
        """Return the account's own Q-table decision for mid-session adaptation."""
        table = self._qtables.get(user_id)
        if table is None:
            _discretize(biometric_state)  # refuse a non-finite state the same way
            return AdaptDecision(None, "no_learned_policy")
        return table.decide(biometric_state)

    def forget_biometric(self, user_id: str) -> bool:
        """Drop the Q-table of ``user_id``: it was learned from reported biometric states.

        Bandits and profiles learned from rewards and parameters are not biometric and
        stay. Returns whether a Q-table was held.
        """
        return self._qtables.pop(user_id, None) is not None

    def erase_user(self, user_id: str) -> int:
        """Drop the account's local profile, goal bandits and Q-table and return their count."""
        removed = int(self._profiles.pop(user_id, None) is not None)
        removed += int(self.forget_biometric(user_id))
        for key in self._ucb.copy():
            if key.rsplit(":", 1)[0] == user_id:
                removed += int(self._ucb.pop(key, None) is not None)
        return removed

    def forget(self, user_id: str) -> None:
        """Drop every in-memory trace of ``user_id`` (profile, bandits, Q-table)."""
        self.erase_user(user_id)

    def record_outcome(
        self,
        user_id: str,
        goal: OptimizationGoal,
        params: dict[str, float],
        reward: float,
        biometric_state: npt.NDArray[np.floating[Any]] | None = None,
        next_state: npt.NDArray[np.floating[Any]] | None = None,
    ) -> None:
        """Credit a session's reward to its suggestion, the Q-table and the user's profile.

        The Q-table learns only when both biometric states are given; the preferred intensity
        moves towards the session's ``modulation_depth`` at the learning rate.
        """
        key = f"{user_id}:{goal.value}"
        profile = self.get_profile(user_id)
        if key in self._ucb:
            self._ucb[key].update(params, reward)
        if biometric_state is not None and next_state is not None:
            self._qtables.setdefault(user_id, QTable()).update(
                biometric_state, params, reward, next_state
            )
        profile.session_count += 1
        if reward > profile.best_score:
            profile.best_score = reward
            profile.best_params = dict(params)
        profile.preferred_intensity += LEARNING_RATE * (
            params.get("modulation_depth", 0.7) - profile.preferred_intensity
        )


def _random_params() -> dict[str, float]:
    return {k: random.uniform(lo, hi) for k, (lo, hi) in PARAM_RANGES.items()}


#: One prime base per parameter for the Halton arm set (PARAM_RANGES order).
_HALTON_BASES = (2, 3, 5, 7, 11, 13, 17, 19)


def _radical_inverse(index: int, base: int) -> float:
    result, scale = 0.0, 1.0 / base
    while index > 0:
        index, digit = divmod(index, base)
        result += digit * scale
        scale /= base
    return result


def _arm_params(idx: int) -> dict[str, float]:
    """Arm ``idx`` as one point of a Halton set filling the whole parameter box."""
    return {
        k: lo + _radical_inverse(idx + 1, base) * (hi - lo)
        for (k, (lo, hi)), base in zip(PARAM_RANGES.items(), _HALTON_BASES, strict=True)
    }


def _normalised(params: dict[str, float]) -> list[float]:
    return [
        (float(params.get(k, lo)) - lo) / max(hi - lo, 1e-6) for k, (lo, hi) in PARAM_RANGES.items()
    ]


def _nearest_arm(params: dict[str, float], n: int) -> int:
    """Return the arm closest to ``params`` in the normalised parameter box."""
    point = _normalised(params)
    return min(
        range(n),
        key=lambda i: sum(
            (a - b) ** 2 for a, b in zip(_normalised(_arm_params(i)), point, strict=True)
        ),
    )


def _action_key(params: dict[str, float]) -> tuple[int, ...]:
    """Bin every parameter into STATE_BINS bins: one Q-table action per binned set."""
    return tuple(int(min(STATE_BINS - 1, max(0.0, v * STATE_BINS))) for v in _normalised(params))


def _discretize(state: npt.NDArray[np.floating[Any]]) -> tuple[int, ...]:
    """Bin the first eight state values (expected in [0, 1]); a non-finite value is refused."""
    values = [float(v) for v in state[:8]]
    if not all(math.isfinite(v) for v in values):
        raise ValueError("biometric state values must be finite")
    return tuple(int(min(STATE_BINS - 1, max(0.0, v * STATE_BINS))) for v in values)
