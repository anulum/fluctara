# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Optimizer
"""Tests for the protocol optimiser (UCB1 acquisition + Q-table hybrid).

Covers the UCB bandit across the random-exploration, unvisited-arm and UCB1
acquisition phases with the honest ``last_phase`` reporting; the Q-table's
explore/empty/learned action branches and its temporal-difference update; the
``ProtocolOptimizer`` façade — profile creation, the cold-start vs UCB1
rationale, real-time adaptation and outcome recording with its best-score and
UCB-key guards; and the Rust delegation contract for ``suggest`` and the
Q-update, exercised by forcing ``_HAS_RUST`` and injecting stand-in kernels
(the module runs the pure-Python path because ``fluctara_engine`` ships no
``py_ucb1_select``/``py_q_update`` in this build).

Consolidated from the dissolved test_intelligence_batch2.py and
test_intelligence_extended.py buckets — this is the dedicated per-module test
surface for ``intelligence/optimizer.py`` (neither bucket was a dedicated file).
"""

from __future__ import annotations

import random

import numpy as np
import pytest

import fluctara.intelligence.optimizer as opt_mod
from fluctara.intelligence.optimizer import (
    STATE_BINS,
    OptimizationGoal,
    ProtocolOptimizer,
    QTable,
    UCBOptimizer,
    _discretize,
    _params_to_index,
)


def _seed_ucb_phase(n_candidates: int = 1) -> UCBOptimizer:
    """Return a bandit whose next ``suggest`` runs in the UCB1 phase.

    A single-candidate bandit exits exploration once its only arm has one
    outcome: after ``suggest``+``update`` the arm is visited, so the following
    ``suggest`` finds no unvisited arm and switches ``last_phase`` to ``ucb``.
    This makes the UCB acquisition path deterministically reachable without
    driving 100 real random rounds.
    """
    ucb = UCBOptimizer(n_candidates=n_candidates)
    ucb.update(ucb.suggest(), reward=0.7)
    return ucb


class TestUCBOptimizer:
    def test_suggest_initial_is_exploration(self) -> None:
        opt = UCBOptimizer(n_candidates=5)
        params = opt.suggest()
        assert "beat_frequency" in params
        assert "carrier_frequency" in params
        assert opt.last_phase == "exploration"

    def test_suggest_and_update_cycle(self) -> None:
        opt = UCBOptimizer(n_candidates=3)
        for _ in range(5):
            params = opt.suggest()
            opt.update(params, reward=0.7)
        assert isinstance(opt.suggest(), dict)

    def test_transitions_from_exploration_to_ucb(self) -> None:
        # The bandit explores (random then unvisited arms) until every arm has
        # an outcome, then the pure-Python UCB1 acquisition drives the choice.
        opt = UCBOptimizer(n_candidates=5)
        assert opt.last_phase == "exploration"
        for _ in range(40):
            params = opt.suggest()
            opt.update(params, reward=0.7)
        opt.suggest()
        assert opt.last_phase == "ucb"

    def test_suggest_ucb_phase_delegates_to_rust(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # With the Rust engine present the UCB1 arm selection is delegated to
        # py_ucb1_select; force _HAS_RUST and inject a stand-in that pins the
        # dispatch (arm 0) so the delegation branch is exercised in this build.
        monkeypatch.setattr(opt_mod, "_HAS_RUST", True)
        monkeypatch.setattr(opt_mod, "_rust_ucb1", lambda arms, total: 0, raising=False)
        ucb = _seed_ucb_phase()
        params = ucb.suggest()
        assert ucb.last_phase == "ucb"
        assert "beat_frequency" in params


class TestQTable:
    def test_update_does_not_raise(self) -> None:
        qt = QTable()
        s = np.array([0.5] * 8)
        ns = np.array([0.6] * 8)
        action = qt.get_action(s)
        qt.update(s, action, reward=0.8, next_state=ns)

    def test_get_action_explores_below_epsilon(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # random < EXPLORATION → a random proposal regardless of learned values.
        monkeypatch.setattr(random, "random", lambda: 0.0)
        action = QTable().get_action(np.array([0.5] * 8))
        assert "beat_frequency" in action

    def test_get_action_empty_state_falls_back_to_random(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # random ≥ EXPLORATION but the state is unseen → no learned actions →
        # a random proposal (the empty-actions branch).
        monkeypatch.setattr(random, "random", lambda: 0.99)
        action = QTable().get_action(np.array([0.1] * 8))
        assert "beat_frequency" in action

    def test_get_action_uses_learned_best(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # random ≥ EXPLORATION and the state has a learned Q-row → the greedy
        # arm is chosen (the learned-action branch).
        monkeypatch.setattr(random, "random", lambda: 0.99)
        qt = QTable()
        s = np.array([0.5] * 8)
        ns = np.array([0.6] * 8)
        qt.update(s, {"beat_frequency": 20.0}, reward=1.0, next_state=ns)
        action = qt.get_action(s)
        assert "beat_frequency" in action

    def test_update_delegates_to_rust(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # The Rust path computes the temporal-difference update; force _HAS_RUST
        # and inject a stand-in kernel — the stored Q-value must be exactly what
        # the kernel returned, pinning the delegation contract.
        monkeypatch.setattr(opt_mod, "_HAS_RUST", True)
        monkeypatch.setattr(
            opt_mod, "_rust_q", lambda q, reward, max_next, lr, disc: 0.42, raising=False
        )
        qt = QTable()
        s = np.array([0.5] * 8)
        ns = np.array([0.6] * 8)
        action = {"beat_frequency": 20.0}
        qt.update(s, action, reward=0.8, next_state=ns)
        stored = qt._q[_discretize(s)][_params_to_index(action, STATE_BINS**2)]
        assert stored == 0.42


class TestProtocolOptimizer:
    def test_get_profile_creates_default(self) -> None:
        opt = ProtocolOptimizer()
        profile = opt.get_profile("u1")
        assert profile.user_id == "u1"
        assert profile.session_count == 0

    def test_optimize_cold_start_rationale(self) -> None:
        opt = ProtocolOptimizer()
        result = opt.optimize("u1", OptimizationGoal.MAXIMIZE_ENTRAINMENT)
        assert result.params
        assert 0 < result.confidence < 1.0
        # A fresh optimiser is in the cold-start exploration phase — the
        # rationale must say so honestly, not claim "UCB1-optimised".
        assert "Exploring" in result.rationale
        assert "cold-start" in result.rationale

    def test_optimize_ucb_rationale_when_arms_explored(self) -> None:
        # Once the user's bandit has left exploration, optimize() reports the
        # honest UCB1 rationale (not the cold-start one).
        opt = ProtocolOptimizer()
        key = f"u1:{OptimizationGoal.DEEP_STATE.value}"
        opt._ucb[key] = _seed_ucb_phase()
        result = opt.optimize("u1", OptimizationGoal.DEEP_STATE)
        assert "UCB1-optimised" in result.rationale

    def test_adapt_realtime_returns_params(self) -> None:
        opt = ProtocolOptimizer()
        params = opt.adapt_realtime(np.array([0.4] * 8))
        assert "beat_frequency" in params

    def test_record_outcome_updates_profile_and_qtable(self) -> None:
        opt = ProtocolOptimizer()
        result = opt.optimize("u1", OptimizationGoal.DEEP_STATE)
        opt.record_outcome(
            "u1",
            OptimizationGoal.DEEP_STATE,
            result.params,
            reward=0.85,
            biometric_state=np.array([0.5] * 8),
            next_state=np.array([0.7] * 8),
        )
        profile = opt.get_profile("u1")
        assert profile.session_count == 1
        assert profile.best_score == 0.85

    def test_record_outcome_without_prior_optimize_skips_ucb(self) -> None:
        # record_outcome for a (user, goal) that was never optimised finds no
        # UCB key — it must skip the bandit update and still advance the profile.
        opt = ProtocolOptimizer()
        opt.record_outcome(
            "fresh_user", OptimizationGoal.QUICK_RECOVERY, {"beat_frequency": 10.0}, reward=0.5
        )
        assert opt.get_profile("fresh_user").session_count == 1

    def test_record_outcome_without_biometrics_skips_qtable(self) -> None:
        # No biometric/next state → the Q-table update is skipped; the profile
        # and best score still update.
        opt = ProtocolOptimizer()
        r = opt.optimize("u1", OptimizationGoal.MAXIMIZE_ENTRAINMENT)
        opt.record_outcome("u1", OptimizationGoal.MAXIMIZE_ENTRAINMENT, r.params, reward=0.6)
        assert opt.get_profile("u1").best_score == 0.6

    def test_record_outcome_lower_reward_keeps_best_score(self) -> None:
        # A later, weaker outcome must NOT lower the recorded best score
        # (the best-score guard branch).
        opt = ProtocolOptimizer()
        r = opt.optimize("u1", OptimizationGoal.DEEP_STATE)
        opt.record_outcome("u1", OptimizationGoal.DEEP_STATE, r.params, reward=0.9)
        opt.record_outcome("u1", OptimizationGoal.DEEP_STATE, r.params, reward=0.2)
        profile = opt.get_profile("u1")
        assert profile.best_score == 0.9
        assert profile.session_count == 2
