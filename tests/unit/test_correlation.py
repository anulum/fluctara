# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Correlation
"""Tests for the predictive correlation analyzer.

Covers the Pearson coefficient with the insufficient-data and zero-variance
guards, the strength and direction classifiers, the pairwise correlation
matrix, lagged cross-correlation across positive and negative lags, best-lag
selection with the empty return, insight generation, and the describe
variants for concurrent and leading positive/negative relationships, plus a
timing budget.

The Pearson and lagged-correlation methods delegate to the Rust extension
(py_pearson_r, py_lagged_correlation) when it is loaded; the forced-NumPy
tests cover the pure-Python fallback and assert parity with the Rust path.
"""

from __future__ import annotations

import time
from typing import Any

import pytest

from fluctara.intelligence import correlation as correlation_module
from fluctara.intelligence.correlation import CorrelationAnalyzer, pearson_r
from tests.unit._perf_budget import perf_budget


class TestPearson:
    def test_perfect_positive(self) -> None:
        assert pearson_r([1, 2, 3, 4], [2, 4, 6, 8]) == pytest.approx(1.0)

    def test_negative(self) -> None:
        assert pearson_r([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)

    def test_too_few_samples(self) -> None:
        assert pearson_r([1, 2], [1, 2]) == 0.0

    def test_zero_variance(self) -> None:
        assert pearson_r([1, 1, 1], [2, 2, 2]) == 0.0


class TestClassifiers:
    def test_strength_bands(self) -> None:
        s = correlation_module._strength
        assert s(0.9) == "strong"
        assert s(0.5) == "moderate"
        assert s(0.25) == "weak"
        assert s(0.05) == "negligible"

    def test_direction(self) -> None:
        d = correlation_module._direction
        assert d(0.5) == "positive"
        assert d(-0.5) == "negative"
        assert d(0.0) == "none"


class TestCorrelationAnalyzer:
    def _seed(self) -> Any:
        eng = CorrelationAnalyzer()
        eng.add_data("u1", "hr", list(range(20)))
        eng.add_data("u1", "stress", [x * 1.5 for x in range(20)])
        return eng

    def test_compute_matrix(self) -> None:
        matrix = self._seed().compute_matrix("u1")
        assert len(matrix) == 1
        assert matrix[0].strength == "strong"

    def test_compute_lagged_spans_positive_and_negative(self) -> None:
        results = self._seed().compute_lagged("u1", "hr", "stress")
        lags = {r.lag_days for r in results}
        assert any(lag < 0 for lag in lags)
        assert any(lag > 0 for lag in lags)

    def test_find_best_lag(self) -> None:
        assert self._seed().find_best_lag("u1", "hr", "stress") is not None

    def test_find_best_lag_insufficient_data(self) -> None:
        eng = CorrelationAnalyzer()
        eng.add_data("u1", "a", [1.0])
        eng.add_data("u1", "b", [2.0])
        assert eng.find_best_lag("u1", "a", "b") is None

    def test_generate_insights(self) -> None:
        insights = self._seed().generate_insights("u1", min_r=0.3)
        assert insights
        assert insights[0].metrics == ("hr", "stress")

    def test_generate_insights_skips_weak(self) -> None:
        eng = CorrelationAnalyzer()
        eng.add_data("u1", "hr", list(range(20)))
        eng.add_data("u1", "noise", [(-1) ** x * 5.0 for x in range(20)])
        # The weak hr/noise correlation is below the threshold and is dropped.
        insights = eng.generate_insights("u1", min_r=0.5)
        assert all(abs(i.r) >= 0.5 for i in insights)


class TestDescribe:
    def test_concurrent_positive_and_negative(self) -> None:
        assert "move together" in CorrelationAnalyzer._describe("a", "b", 0.8, 0)
        assert "inversely" in CorrelationAnalyzer._describe("a", "b", -0.5, 0)

    def test_leading_positive(self) -> None:
        assert "predict similar" in CorrelationAnalyzer._describe("a", "b", 0.8, 2)

    def test_leading_negative(self) -> None:
        assert "predict opposite" in CorrelationAnalyzer._describe("a", "b", -0.8, -3)


class TestNumpyFallback:
    """The pure-NumPy paths shadowed by the loaded Rust extension."""

    def test_pearson_numpy(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(correlation_module, "_HAS_RUST", False)
        assert pearson_r([1, 2, 3, 4], [2, 4, 6, 8]) == pytest.approx(1.0)
        assert pearson_r([1, 1, 1], [2, 2, 2]) == 0.0
        assert pearson_r([1, 2], [1, 2]) == 0.0

    def test_lagged_numpy_spans_lags(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(correlation_module, "_HAS_RUST", False)
        eng = CorrelationAnalyzer()
        eng.add_data("u1", "hr", list(range(20)))
        eng.add_data("u1", "stress", [x * 1.5 for x in range(20)])
        results = eng.compute_lagged("u1", "hr", "stress")
        lags = {r.lag_days for r in results}
        assert any(lag < 0 for lag in lags)
        assert any(lag > 0 for lag in lags)

    def test_pearson_rust_python_parity(self, monkeypatch: pytest.MonkeyPatch) -> None:
        if not correlation_module._HAS_RUST:
            pytest.skip("Rust engine not built")
        x, y = [1.0, 3.0, 2.0, 5.0, 4.0], [2.0, 5.0, 4.0, 9.0, 8.0]
        rust = pearson_r(x, y)
        monkeypatch.setattr(correlation_module, "_HAS_RUST", False)
        assert rust == pytest.approx(pearson_r(x, y), rel=0.01)


class TestRustDelegation:
    """The Pearson and lagged methods delegate to the Rust symbols when present."""

    def test_pearson_delegates(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(correlation_module, "_HAS_RUST", True, raising=False)
        monkeypatch.setattr(correlation_module, "_rust_pearson_r", lambda x, y: 0.42, raising=False)
        assert pearson_r([1, 2, 3], [1, 2, 3]) == 0.42

    def test_lagged_delegates_and_skips_short_windows(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(correlation_module, "_HAS_RUST", True, raising=False)
        monkeypatch.setattr(
            correlation_module,
            "_rust_lagged_corr",
            lambda a, b, m: [(0, 0.9), (8, 0.5)],
            raising=False,
        )
        eng = CorrelationAnalyzer()
        eng.add_data("u1", "a", list(range(10)))
        eng.add_data("u1", "b", list(range(10)))
        results = eng.compute_lagged("u1", "a", "b")
        # lag 0 keeps n=10; lag 8 gives n=2 (<3) and is skipped.
        assert [r.lag_days for r in results] == [0]


class TestCorrelationPerformance:
    """Matrix computation runs on the insights-dashboard path."""

    def test_matrix_budget(self) -> None:
        eng = CorrelationAnalyzer()
        for m in range(6):
            eng.add_data("u1", f"m{m}", [float(x + m) for x in range(30)])
        start = time.perf_counter()
        for _ in range(2_000):
            eng.compute_matrix("u1")
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"correlation too slow: {elapsed:.3f}s"
