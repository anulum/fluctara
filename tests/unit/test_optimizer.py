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
import pytest

from fluctara.intelligence.optimizer import (
    PARAM_RANGES,
    OptimizationGoal,
    ProtocolOptimizer,
    QTable,
    UCBOptimizer,
    _arm_params,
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
    def test_an_unseen_state_has_no_learned_policy(self) -> None:
        """An unseen state has no learned policy."""
        decision = QTable().decide(np.array([0.5] * 8))
        assert decision.action is None
        assert decision.basis == "no_learned_policy"

    def test_a_learned_state_answers_with_the_reported_parameters(self) -> None:
        # Seed 2 starts above EXPLORATION, so the greedy branch answers.
        """A learned state answers with the reported parameters."""
        random.seed(2)
        qt = QTable()
        s, ns = np.array([0.5] * 8), np.array([0.6] * 8)
        used = {"beat_frequency": 6.0, "carrier_frequency": 400.0, "volume": 0.9}
        qt.update(s, used, reward=1.0, next_state=ns)
        decision = qt.decide(s)
        assert decision.basis == "learned"
        assert decision.action == used  # not a point on one diagonal of all parameters

    def test_the_best_of_two_learned_actions_wins(self) -> None:
        """The best of two learned actions wins."""
        random.seed(2)
        qt = QTable()
        s, ns = np.array([0.5] * 8), np.array([0.6] * 8)
        qt.update(s, {"beat_frequency": 6.0}, reward=0.1, next_state=ns)
        qt.update(s, {"beat_frequency": 30.0}, reward=1.0, next_state=ns)
        assert qt.decide(s).action == {"beat_frequency": 30.0}

    def test_exploration_is_labelled(self) -> None:
        # Seed 1 starts below EXPLORATION, exercising the random proposal.
        """Exploration is labelled."""
        qt = QTable()
        s = np.array([0.5] * 8)
        qt.update(s, {"beat_frequency": 6.0}, reward=1.0, next_state=s)
        random.seed(1)
        decision = qt.decide(s)
        assert decision.basis == "exploration"
        assert decision.action is not None and "beat_frequency" in decision.action

    def test_a_non_finite_state_is_refused(self) -> None:
        """A non-finite state is refused."""
        with pytest.raises(ValueError, match="finite"):
            QTable().decide(np.array([float("nan")] + [0.5] * 7))


class TestArms:
    """The bandit's arms spread through the whole parameter box."""

    def test_arms_vary_every_parameter_independently(self) -> None:
        """Arms vary every parameter independently."""
        arms = [_arm_params(i) for i in range(100)]
        beats = [a["beat_frequency"] for a in arms]
        volumes = [a["volume"] for a in arms]
        # On the former diagonal every parameter rose together (correlation 1).
        assert abs(float(np.corrcoef(beats, volumes)[0, 1])) < 0.5
        for key, (lo, hi) in PARAM_RANGES.items():
            values = [a[key] for a in arms]
            assert lo <= min(values) and max(values) <= hi
            assert max(values) - min(values) > 0.8 * (hi - lo)

    def test_a_reward_without_a_pending_suggestion_goes_to_the_nearest_arm(self) -> None:
        """A reward without a pending suggestion goes to the nearest arm."""
        opt = UCBOptimizer(n_candidates=10)
        opt.update(_arm_params(3), reward=0.7)
        assert dict(opt._counts) == {3: 1}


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
        assert result.confidence is None  # nothing is calibrated
        assert result.observed_sessions == 0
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

    def test_adapt_realtime_answers_from_the_accounts_own_table(self) -> None:
        """adapt_realtime answers from the account's own Q-table only."""
        random.seed(2)
        opt = ProtocolOptimizer()
        state, after = np.array([0.4] * 8), np.array([0.6] * 8)
        assert opt.adapt_realtime("u1", state).basis == "no_learned_policy"
        opt.record_outcome(
            "u1",
            OptimizationGoal.DEEP_STATE,
            {"beat_frequency": 4.0},
            reward=0.9,
            biometric_state=state,
            next_state=after,
        )
        assert opt.adapt_realtime("u1", state).action == {"beat_frequency": 4.0}
        # Another account's outcomes never steer this one.
        assert opt.adapt_realtime("u2", state).basis == "no_learned_policy"
        with pytest.raises(ValueError, match="finite"):
            opt.adapt_realtime("u2", np.array([float("inf")] * 8))

    def test_forget_drops_every_trace_of_an_account(self) -> None:
        """forget drops every in-memory trace of an account."""
        opt = ProtocolOptimizer()
        opt.optimize("u1", OptimizationGoal.DEEP_STATE)
        opt.optimize("u10", OptimizationGoal.DEEP_STATE)
        opt.record_outcome(
            "u1",
            OptimizationGoal.DEEP_STATE,
            {"beat_frequency": 4.0},
            reward=0.9,
            biometric_state=np.array([0.4] * 8),
            next_state=np.array([0.6] * 8),
        )
        opt.forget("u1")
        assert opt.adapt_realtime("u1", np.array([0.4] * 8)).basis == "no_learned_policy"
        assert opt.get_profile("u1").session_count == 0
        assert list(opt._ucb) == [f"u10:{OptimizationGoal.DEEP_STATE.value}"]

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
