# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — UCB arm selection with and without the compiled engine
"""The UCB optimiser chooses the same arms with and without the compiled engine.

The engine used to return the last of equal scores and the Python floor started from a
score of -1, so equal scores and strongly negative rewards chose different arms depending
on what was installed. Each test replays one history, with the same seeded exploration,
on both implementations and requires the same suggestions; they are defined only where
the engine is installed, since there is nothing to compare without it.
"""

from __future__ import annotations

import math
import random

import pytest

import fluctara.intelligence.optimizer as optimizer_module
from fluctara.intelligence.optimizer import UCBOptimizer

if optimizer_module._HAS_RUST:
    from fluctara_engine import py_ucb1_select

    def _replay(
        monkeypatch: pytest.MonkeyPatch, native: bool, rewards: list[float], arms: int
    ) -> list[tuple[str, dict[str, float]]]:
        """Return each suggestion and its phase for ``rewards`` on one implementation."""
        monkeypatch.setattr(optimizer_module, "_HAS_RUST", native)
        state = random.getstate()
        random.seed(20261121)
        try:
            optimizer = UCBOptimizer(n_candidates=arms)
            history = []
            for reward in rewards:
                suggestion = optimizer.suggest()
                history.append((optimizer.last_phase, suggestion))
                optimizer.update(suggestion, reward)
            return history
        finally:
            random.setstate(state)

    def _same_on_both(monkeypatch: pytest.MonkeyPatch, rewards: list[float], arms: int) -> None:
        """Require identical suggestions on both implementations, past exploration."""
        native = _replay(monkeypatch, True, rewards, arms)
        python = _replay(monkeypatch, False, rewards, arms)
        assert [phase for phase, _ in native].count("ucb") >= len(rewards) // 2
        assert native == python

    def test_equal_rewards_choose_the_same_arms() -> None:
        """Equal rewards make equal scores; both implementations take the first."""
        with pytest.MonkeyPatch.context() as monkeypatch:
            _same_on_both(monkeypatch, [0.5] * 40, arms=4)

    def test_rounded_rewards_choose_the_same_arms() -> None:
        """Rewards rounded to one decimal tie often and mix signs."""
        draws = random.Random(7)
        with pytest.MonkeyPatch.context() as monkeypatch:
            _same_on_both(
                monkeypatch, [round(draws.uniform(-2.0, 2.0), 1) for _ in range(60)], arms=6
            )

    def test_strongly_negative_rewards_choose_the_same_arms() -> None:
        """Every score falls below -1; the best arm still wins on both, not the first."""
        draws = random.Random(11)
        with pytest.MonkeyPatch.context() as monkeypatch:
            _same_on_both(monkeypatch, [draws.uniform(-8.0, -4.0) for _ in range(40)], arms=4)

    def test_the_engine_takes_the_first_of_equal_scores_and_skips_nan() -> None:
        """Ties go to the earliest arm, a NaN average never wins, no arms answer 0."""
        assert py_ucb1_select([(0.5, 2), (0.5, 2), (0.5, 2)], 6) == 0
        assert py_ucb1_select([(0.2, 2), (0.8, 2), (0.8, 2)], 6) == 1
        assert py_ucb1_select([(-5.0, 1), (-3.0, 1), (-4.0, 1)], 3) == 1
        assert py_ucb1_select([(math.nan, 3), (0.1, 3), (0.1, 3)], 9) == 1
        assert py_ucb1_select([], 0) == 0
