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
``ProtocolOptimizer`` façade — profile creation, the cold-start to UCB1
transition, real-time adaptation and outcome recording with its best-score and
UCB-key guards. CI runs the same public contract with and without the compiled
Rust kernels.

Consolidated from the dissolved test_intelligence_batch2.py and
test_intelligence_extended.py buckets — this is the dedicated per-module test
surface for ``intelligence/optimizer.py`` (neither bucket was a dedicated file).
"""

from __future__ import annotations

import random

import numpy as np

from fluctara.intelligence.optimizer import (
    OptimizationGoal,
    ProtocolOptimizer,
    QTable,
    UCBOptimizer,
)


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


class TestQTable:
    def test_update_does_not_raise(self) -> None:
        qt = QTable()
        s = np.array([0.5] * 8)
        ns = np.array([0.6] * 8)
        action = qt.get_action(s)
        qt.update(s, action, reward=0.8, next_state=ns)

    def test_get_action_explores_below_epsilon(self) -> None:
        # Seed 1 starts below EXPLORATION, exercising the real RNG path.
        random.seed(1)
        action = QTable().get_action(np.array([0.5] * 8))
        assert "beat_frequency" in action

    def test_get_action_empty_state_falls_back_to_random(self) -> None:
        # Seed 2 starts above EXPLORATION; an unseen state then uses a real
        # random proposal through the empty-actions branch.
        random.seed(2)
        action = QTable().get_action(np.array([0.1] * 8))
        assert "beat_frequency" in action

    def test_get_action_uses_learned_best(self) -> None:
        # Seed 2 starts above EXPLORATION and a learned Q-row drives the greedy
        # action branch.
        random.seed(2)
        qt = QTable()
        s = np.array([0.5] * 8)
        ns = np.array([0.6] * 8)
        qt.update(s, {"beat_frequency": 20.0}, reward=1.0, next_state=ns)
        action = qt.get_action(s)
        assert "beat_frequency" in action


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
        # Drive the real façade until every arm has an attributed outcome.
        # Before the pending-arm fix, profile scaling prevented this transition
        # indefinitely because outcomes were hashed into different arms.
        random.seed(0)
        opt = ProtocolOptimizer()
        for cycle in range(250):
            result = opt.optimize("u1", OptimizationGoal.DEEP_STATE)
            if "UCB1-optimised" in result.rationale:
                break
            opt.record_outcome(
                "u1",
                OptimizationGoal.DEEP_STATE,
                result.params,
                reward=(cycle % 7) / 7,
            )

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
