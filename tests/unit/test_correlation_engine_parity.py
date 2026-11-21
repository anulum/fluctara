# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Correlation results with and without the compiled engine
"""The correlation analyser answers the same with and without the compiled engine.

Each case runs the public analyser once on the engine and once on the Python floor and
requires the same reported correlations: lag, rounded coefficient, sample size, strength
and direction. The tests are defined only where the engine is installed, since there is
nothing to compare without it.
"""

from __future__ import annotations

import random

import pytest

import fluctara.intelligence.correlation as correlation
from fluctara.intelligence.correlation import CorrelationAnalyzer, CorrelationResult, pearson_r

if correlation._HAS_RUST:
    draws = random.Random(20261121)
    SERIES = {
        "twenty days": (
            [draws.gauss(0.0, 1.0) for _ in range(20)],
            [draws.gauss(0.0, 1.0) for _ in range(20)],
        ),
        "unequal lengths": (
            [draws.random() for _ in range(12)],
            [draws.random() for _ in range(9)],
        ),
        "one week": ([1.0, 2.0, 3.0, 5.0, 4.0, 6.0, 7.0], [2.0, 1.0, 4.0, 3.0, 6.0, 5.0, 8.0]),
        "a constant metric": ([1.0] * 8, [float(day) for day in range(8)]),
        "two days": ([1.0, 2.0], [2.0, 1.0]),
    }

    def _analysed(
        monkeypatch: pytest.MonkeyPatch, native: bool, a: list[float], b: list[float]
    ) -> tuple[list[CorrelationResult], list[CorrelationResult], CorrelationResult | None]:
        """Return the lagged correlations, the matrix and the best lag on one implementation."""
        monkeypatch.setattr(correlation, "_HAS_RUST", native)
        analyser = CorrelationAnalyzer(max_lag_days=7)
        analyser.add_data("account", "sleep", a)
        analyser.add_data("account", "mood", b)
        return (
            analyser.compute_lagged("account", "sleep", "mood"),
            analyser.compute_matrix("account"),
            analyser.find_best_lag("account", "sleep", "mood"),
        )

    @pytest.mark.parametrize("name", sorted(SERIES))
    def test_both_implementations_report_the_same_correlations(
        monkeypatch: pytest.MonkeyPatch, name: str
    ) -> None:
        """Lagged correlations, the matrix and the best lag agree after rounding."""
        a, b = SERIES[name]
        assert _analysed(monkeypatch, True, a, b) == _analysed(monkeypatch, False, a, b)

    @pytest.mark.parametrize("name", sorted(SERIES))
    def test_the_raw_coefficient_differs_by_summation_order_at_most(
        monkeypatch: pytest.MonkeyPatch, name: str
    ) -> None:
        """The unrounded coefficient agrees to floating-point summation order."""
        a, b = SERIES[name]
        monkeypatch.setattr(correlation, "_HAS_RUST", True)
        native = pearson_r(a, b)
        monkeypatch.setattr(correlation, "_HAS_RUST", False)
        assert pearson_r(a, b) == pytest.approx(native, rel=1e-12, abs=1e-15)
