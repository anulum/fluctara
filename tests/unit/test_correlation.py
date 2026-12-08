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

CI runs this same public contract against the compiled Rust extension and the
Python-only fallback.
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

    def test_find_best_lag(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A unique two-day delayed signal selects the correct lead, metrics and aligned samples."""
        engine = CorrelationAnalyzer()
        values = [
            0.0,
            3.0,
            -2.0,
            5.0,
            1.0,
            -4.0,
            2.0,
            8.0,
            -1.0,
            6.0,
            -3.0,
            4.0,
            9.0,
            -5.0,
            7.0,
            2.0,
            -6.0,
            10.0,
            -2.0,
            1.0,
        ]
        engine.add_data("u1", "hr", values)
        engine.add_data("u1", "stress", [9.0, -8.0] + [value * 1.5 for value in values[:-2]])
        available_backend = engine.find_best_lag("u1", "hr", "stress")
        monkeypatch.setattr(correlation_module, "_HAS_RUST", False)
        python_backend = engine.find_best_lag("u1", "hr", "stress")
        for result in (available_backend, python_backend):
            assert result is not None
            assert result.metric_a == "hr"
            assert result.metric_b == "stress"
            assert result.lag_days == 2
            assert result.sample_size == 18
            assert result.r == pytest.approx(1.0)
            assert result.strength == "strong"
            assert result.direction == "positive"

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

    def _matrix_result(self, series: list[float]) -> Any:
        eng = CorrelationAnalyzer()
        eng.add_data("u1", "reference", [-3, -2, -1, 0, 1, 2, 3])
        eng.add_data("u1", "response", series)

        (result,) = eng.compute_matrix("u1")
        return result

    def test_matrix_reports_a_strong_positive_relationship(self) -> None:
        result = self._matrix_result([-3, -2, -1, 0, 1, 2, 3])
        assert result.strength == "strong"
        assert result.direction == "positive"

    def test_matrix_reports_a_moderate_positive_relationship(self) -> None:
        result = self._matrix_result([-1, -1, -1, -1, 0, 1, -1])
        assert result.strength == "moderate"
        assert result.direction == "positive"

    def test_matrix_reports_a_weak_positive_relationship(self) -> None:
        result = self._matrix_result([-1, -1, -1, 1, -1, -1, 0])
        assert result.strength == "weak"
        assert result.direction == "positive"

    def test_matrix_reports_a_negligible_unsigned_relationship(self) -> None:
        result = self._matrix_result([-1, 1, -1, 1, 0, 1, -1])
        assert result.strength == "negligible"
        assert result.direction == "none"

    def test_matrix_reports_a_moderate_negative_relationship(self) -> None:
        result = self._matrix_result([-1, 1, 0, -1, -1, -1, -1])
        assert result.strength == "moderate"
        assert result.direction == "negative"

    def _concurrent_insight(self, response: list[float]) -> Any:
        eng = CorrelationAnalyzer(max_lag_days=0)
        eng.add_data("u1", "a", [0, 1, 2, 3, 4, 5, 6])
        eng.add_data("u1", "b", response)

        (insight,) = eng.generate_insights("u1", min_r=0.3)
        return insight

    def test_insight_describes_a_concurrent_positive_relationship(self) -> None:
        insight = self._concurrent_insight([0, 1, 2, 3, 4, 5, 6])
        assert "move together" in insight.summary
        assert insight.lag_days == 0

    def test_insight_describes_a_concurrent_negative_relationship(self) -> None:
        insight = self._concurrent_insight([6, 5, 4, 3, 2, 1, 0])
        assert "move inversely" in insight.summary
        assert insight.lag_days == 0

    def _lead_lag_insight(
        self,
        reverse_lead: bool,
        invert: bool,
    ) -> Any:
        base = [
            0.0,
            1.0,
            0.0,
            -1.0,
            0.0,
            0.5,
            -0.5,
            1.0,
            -1.0,
            0.0,
            0.2,
            -0.7,
            0.9,
            -0.1,
            0.3,
            -0.2,
            0.8,
            -0.9,
            0.4,
            -0.4,
        ]
        shifted = [0.0, 0.0, *base[:-2]]
        if invert:
            shifted = [-value for value in shifted]
        a, b = (shifted, base) if reverse_lead else (base, shifted)
        eng = CorrelationAnalyzer(max_lag_days=4)
        eng.add_data("u1", "a", a)
        eng.add_data("u1", "b", b)

        (insight,) = eng.generate_insights("u1", min_r=0.0)
        return insight

    def test_insight_describes_a_positive_forward_lead(self) -> None:
        insight = self._lead_lag_insight(reverse_lead=False, invert=False)
        assert "predict similar" in insight.summary
        assert insight.lag_days == 2
        assert insight.actionable is True

    def test_insight_describes_a_negative_forward_lead(self) -> None:
        insight = self._lead_lag_insight(reverse_lead=False, invert=True)
        assert "predict opposite" in insight.summary
        assert insight.lag_days == 2
        assert insight.actionable is True

    def test_insight_describes_a_positive_reverse_lead(self) -> None:
        insight = self._lead_lag_insight(reverse_lead=True, invert=False)
        assert "predict similar" in insight.summary
        assert insight.lag_days == -2
        assert insight.actionable is True

    def test_insight_describes_a_negative_reverse_lead(self) -> None:
        insight = self._lead_lag_insight(reverse_lead=True, invert=True)
        assert "predict opposite" in insight.summary
        assert insight.lag_days == -2
        assert insight.actionable is True

    def test_lagged_results_drop_windows_with_fewer_than_three_samples(self) -> None:
        eng = CorrelationAnalyzer(max_lag_days=8)
        eng.add_data("u1", "a", list(range(10)))
        eng.add_data("u1", "b", list(range(10)))

        results = eng.compute_lagged("u1", "a", "b")

        assert {result.lag_days for result in results} == set(range(-7, 8))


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
