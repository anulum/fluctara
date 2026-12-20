# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Correlation
"""Predictive correlation analyzer: discovers relationships between biometric signals.

Computes Pearson correlation matrix, lagged cross-correlations, and generates
human-readable insights from signal co-occurrence patterns.

Rust path: py_pearson_r (correlation coefficient),
py_lagged_correlation (cross-correlation at multiple lags).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fluctara_engine import (
        py_lagged_correlation as _rust_lagged_corr,
    )
    from fluctara_engine import (
        py_pearson_r as _rust_pearson_r,
    )
else:
    try:
        from fluctara_engine import (
            py_lagged_correlation as _rust_lagged_corr,
        )
        from fluctara_engine import (
            py_pearson_r as _rust_pearson_r,
        )
    except ImportError:
        _rust_lagged_corr = None
        _rust_pearson_r = None

_HAS_RUST = _rust_lagged_corr is not None


@dataclass
class CorrelationResult:
    """Pearson correlation of two metrics at a lag, with its strength and direction."""

    metric_a: str
    metric_b: str
    r: float
    strength: str  # strong, moderate, weak, negligible
    direction: str  # positive, negative, none
    lag_days: int = 0  # 0 = concurrent, +N = a leads b by N days
    sample_size: int = 0


@dataclass
class CorrelationInsight:
    """A readable summary of one correlation and whether it is actionable."""

    summary: str
    metrics: tuple[str, str]
    r: float
    lag_days: int
    actionable: bool = False


def pearson_r(x: list[float], y: list[float]) -> float:
    """Pearson correlation coefficient. Returns 0.0 if insufficient data.

    Delegates to Rust when the compiled extension is available.
    """
    if _HAS_RUST:
        return _rust_pearson_r(x, y)
    n = min(len(x), len(y))
    if n < 3:
        return 0.0
    x, y = x[:n], y[:n]
    mx = sum(x) / n
    my = sum(y) / n
    num = sum((xi - mx) * (yi - my) for xi, yi in zip(x, y, strict=True))
    dx = math.sqrt(sum((xi - mx) ** 2 for xi in x))
    dy = math.sqrt(sum((yi - my) ** 2 for yi in y))
    if dx == 0 or dy == 0:
        return 0.0
    return num / (dx * dy)


def _strength(r: float) -> str:
    ar = abs(r)
    if ar >= 0.7:
        return "strong"
    if ar >= 0.4:
        return "moderate"
    if ar >= 0.2:
        return "weak"
    return "negligible"


def _direction(r: float) -> str:
    if r > 0.1:
        return "positive"
    if r < -0.1:
        return "negative"
    return "none"


class CorrelationAnalyzer:
    """Discovers and tracks cross-metric correlations over time."""

    def __init__(self, max_lag_days: int = 7):
        """Look for correlations lagged up to ``max_lag_days`` either way; no data held yet."""
        self._max_lag = max_lag_days
        self._data: dict[str, dict[str, list[float]]] = {}

    def add_data(self, user_id: str, metric: str, values: list[float]) -> None:
        """Add daily metric values (most recent last)."""
        self._data.setdefault(user_id, {})[metric] = list(values)

    def compute_matrix(self, user_id: str) -> list[CorrelationResult]:
        """Compute pairwise correlation matrix for all metrics of a user."""
        metrics = self._data.get(user_id, {})
        names = sorted(metrics.keys())
        results: list[CorrelationResult] = []
        for i, a in enumerate(names):
            for b in names[i + 1 :]:
                r = pearson_r(metrics[a], metrics[b])
                n = min(len(metrics[a]), len(metrics[b]))
                results.append(
                    CorrelationResult(
                        metric_a=a,
                        metric_b=b,
                        r=round(r, 3),
                        strength=_strength(r),
                        direction=_direction(r),
                        lag_days=0,
                        sample_size=n,
                    )
                )
        return results

    def compute_lagged(self, user_id: str, metric_a: str, metric_b: str) -> list[CorrelationResult]:
        """Compute cross-correlation at multiple lags to find lead/lag relationships.

        Positive lag means metric_a leads metric_b by N days.
        Rust path: py_lagged_correlation (cross-correlation at multiple lags).
        """
        metrics = self._data.get(user_id, {})
        a_vals = metrics.get(metric_a, [])
        b_vals = metrics.get(metric_b, [])
        results: list[CorrelationResult] = []

        if _HAS_RUST and len(a_vals) >= 3 and len(b_vals) >= 3:
            raw = _rust_lagged_corr(a_vals, b_vals, self._max_lag)
            for lag, r in raw:
                n = min(len(a_vals), len(b_vals)) - abs(lag)
                results.append(
                    CorrelationResult(
                        metric_a=metric_a,
                        metric_b=metric_b,
                        r=round(r, 3),
                        strength=_strength(r),
                        direction=_direction(r),
                        lag_days=lag,
                        sample_size=n,
                    )
                )
            return results

        for lag in range(-self._max_lag, self._max_lag + 1):
            if lag >= 0:
                a_slice = a_vals[: len(a_vals) - lag] if lag > 0 else a_vals
                b_slice = b_vals[lag:]
            else:
                a_slice = a_vals[-lag:]
                b_slice = b_vals[: len(b_vals) + lag]

            n = min(len(a_slice), len(b_slice))
            if n < 3:
                continue
            r = pearson_r(a_slice[:n], b_slice[:n])
            results.append(
                CorrelationResult(
                    metric_a=metric_a,
                    metric_b=metric_b,
                    r=round(r, 3),
                    strength=_strength(r),
                    direction=_direction(r),
                    lag_days=lag,
                    sample_size=n,
                )
            )
        return results

    def find_best_lag(self, user_id: str, metric_a: str, metric_b: str) -> CorrelationResult | None:
        """Find the lag with strongest absolute correlation."""
        lagged = self.compute_lagged(user_id, metric_a, metric_b)
        if not lagged:
            return None
        return max(lagged, key=lambda c: abs(c.r))

    def generate_insights(self, user_id: str, min_r: float = 0.3) -> list[CorrelationInsight]:
        """Generate human-readable insights from significant correlations."""
        matrix = self.compute_matrix(user_id)
        insights: list[CorrelationInsight] = []

        for corr in matrix:
            if abs(corr.r) < min_r:
                continue
            best = self.find_best_lag(user_id, corr.metric_a, corr.metric_b)
            lag = best.lag_days if best and abs(best.r) > abs(corr.r) else 0
            r_val = best.r if best and abs(best.r) > abs(corr.r) else corr.r

            summary = self._describe(corr.metric_a, corr.metric_b, r_val, lag)
            actionable = abs(r_val) >= 0.5 and lag != 0
            insights.append(
                CorrelationInsight(
                    summary=summary,
                    metrics=(corr.metric_a, corr.metric_b),
                    r=round(r_val, 3),
                    lag_days=lag,
                    actionable=actionable,
                )
            )
        return insights

    @staticmethod
    def _describe(a: str, b: str, r: float, lag: int) -> str:
        strength = _strength(r)
        if lag == 0:
            if r > 0:
                return f"{a} and {b} tend to move together ({strength} positive, r={r:.2f})"
            return f"{a} and {b} tend to move inversely ({strength} negative, r={r:.2f})"
        if lag > 0:
            leader, follower = a, b
        else:
            leader, follower = b, a
            lag = -lag
        if r > 0:
            return (
                f"Changes in {leader} predict similar changes in {follower} "
                f"{lag} day(s) later ({strength}, r={r:.2f})"
            )
        return (
            f"Changes in {leader} predict opposite changes in {follower} "
            f"{lag} day(s) later ({strength}, r={r:.2f})"
        )
