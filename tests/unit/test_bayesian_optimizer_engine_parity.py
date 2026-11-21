# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bayesian parameter suggestions with and without the compiled engine
"""The Bayesian optimiser suggests the same parameters with and without the compiled engine.

The same seeded sampling and the same observed scores are replayed on each implementation;
every suggestion, predicted score and confidence must agree, including a parameter whose
range has no width. Defined only where the engine is installed.
"""

from __future__ import annotations

import random

import pytest

import fluctara.intelligence.adaptive as adaptive
from fluctara.intelligence.adaptive import BayesianOptimizer

if adaptive._HAS_RUST:
    BOUNDS = {
        "everyday ranges": {
            "beat": (4.0, 40.0),
            "intensity": (0.1, 0.9),
            "noise_ratio": (0.0, 0.5),
        },
        "a fixed beat": {"beat": (10.0, 10.0), "intensity": (0.1, 0.9)},
    }

    def _replay(
        monkeypatch: pytest.MonkeyPatch, native: bool, bounds: dict[str, tuple[float, float]]
    ) -> list[tuple[dict[str, float], float, float]]:
        """Return each suggestion for twenty seeded observations on one implementation."""
        monkeypatch.setattr(adaptive, "_HAS_RUST", native)
        scores = random.Random(2)
        state = random.getstate()
        random.seed(11)
        try:
            optimizer = BayesianOptimizer(bounds)
            history = []
            for _ in range(20):
                suggestion = optimizer.suggest()
                history.append(
                    (suggestion.params, suggestion.predicted_score, suggestion.confidence)
                )
                optimizer.add_observation(suggestion.params, scores.uniform(0.0, 1.0))
            return history
        finally:
            random.setstate(state)

    @pytest.mark.parametrize("name", sorted(BOUNDS))
    def test_both_implementations_suggest_the_same_parameters(
        monkeypatch: pytest.MonkeyPatch, name: str
    ) -> None:
        """Suggested parameters are identical; predicted scores and confidence agree."""
        native = _replay(monkeypatch, True, BOUNDS[name])
        python = _replay(monkeypatch, False, BOUNDS[name])
        assert [params for params, _, _ in python] == [params for params, _, _ in native]
        assert [score for _, score, _ in python] == pytest.approx(
            [score for _, score, _ in native], rel=1e-9, abs=1e-12
        )
        assert [confidence for _, _, confidence in python] == [
            confidence for _, _, confidence in native
        ]
