# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Predictive Health Trend, Forecast and Risk Rules
"""Trend wording, linear forecasts and the risk rule over readings of registered metrics.

Both predictive health stores (in memory and ORM) call these functions, so a reading gives
the same trend, forecast and risk wherever it is stored.

- A trend fits a least-squares line to the most recent readings in recorded order and
  expresses the fitted change across them as a percentage of their mean. A change of at
  least the metric's significant percentage is a trend: ``improving`` or ``declining`` for
  a metric with a direction, ``rising`` or ``falling`` for a neutral one; otherwise
  ``stable``. With a mean of zero any non-zero slope is a trend.
- A forecast fits a least-squares line to the last 30 readings against their recording time
  in days and extrapolates it to each of the next days after the last reading. It needs at
  least 3 readings spanning at least a day, otherwise it predicts nothing. It is a linear
  extrapolation, with no interval and no bound on the values.
- The risk level is a rule over trends, not a clinical assessment (see ``RISK_BASIS``).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from fluctara.predictive.metrics import MetricDefinition, MetricDirection

#: Readings a trend analyses when the caller names no window.
DEFAULT_TREND_WINDOW = 14
#: Most recent readings a forecast fits.
FORECAST_READINGS = 30
#: Fewest readings a forecast needs.
MIN_FORECAST_READINGS = 3
#: Shortest span, in days, the fitted readings must cover before a per-day extrapolation is made.
MIN_FORECAST_SPAN_DAYS = 1.0

#: How the risk level is derived and what it is not.
RISK_BASIS = (
    "Share of the metrics with a direction and at least two readings whose trend over the "
    f"last {DEFAULT_TREND_WINDOW} readings is declining: below 0.3 low, from 0.3 moderate, "
    "from 0.5 high, from 0.8 critical. A rule over recorded trends, not a clinical risk "
    "assessment."
)

#: How a forecast is computed.
FORECAST_METHOD = (
    f"Least-squares line over the last {FORECAST_READINGS} readings against recording time in "
    f"days, extrapolated to each following day after the last reading; needs "
    f"{MIN_FORECAST_READINGS} readings spanning {MIN_FORECAST_SPAN_DAYS:g} day; no interval, "
    "no bounds."
)


class TrendDirection(StrEnum):
    """Wording of a metric's recent change."""

    IMPROVING = "improving"
    STABLE = "stable"
    DECLINING = "declining"
    RISING = "rising"
    FALLING = "falling"


class RiskLevel(StrEnum):
    """Level of the trend-based risk rule."""

    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    CRITICAL = "critical"


def least_squares_line(xs: Sequence[float], ys: Sequence[float]) -> tuple[float, float]:
    """Return the slope and intercept of the least-squares line through ``(xs, ys)``.

    With fewer than two distinct ``xs`` the slope is 0 and the intercept is the mean of ``ys``.
    """
    n = len(ys)
    x_mean = sum(xs) / n
    y_mean = sum(ys) / n
    den = sum((x - x_mean) ** 2 for x in xs)
    if den == 0:
        return 0.0, y_mean
    slope = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, ys, strict=True)) / den
    return slope, y_mean - slope * x_mean


def classify_trend(definition: MetricDefinition, values: Sequence[float]) -> TrendDirection:
    """Word the change fitted across ``values`` (recorded order) for ``definition``."""
    if len(values) < 2:
        return TrendDirection.STABLE
    slope, _ = least_squares_line(range(len(values)), values)
    change_pct = fitted_change_pct(values)
    if change_pct is None:
        significant, rising = slope != 0, slope > 0
    else:
        significant = abs(change_pct) >= definition.significant_change_pct
        rising = change_pct > 0
    if not significant:
        return TrendDirection.STABLE
    if definition.direction is MetricDirection.NEUTRAL:
        return TrendDirection.RISING if rising else TrendDirection.FALLING
    better = rising == (definition.direction is MetricDirection.HIGHER_IS_BETTER)
    return TrendDirection.IMPROVING if better else TrendDirection.DECLINING


def fitted_change_pct(values: Sequence[float]) -> float | None:
    """Return the fitted change across ``values`` as a percentage of their mean.

    Returns ``None`` for fewer than two values or a mean of zero, where no percentage exists.
    """
    n = len(values)
    if n < 2:
        return None
    mean = sum(values) / n
    if mean == 0:
        return None
    slope, _ = least_squares_line(range(n), values)
    return slope * (n - 1) / abs(mean) * 100.0


def trend_summary(
    definition: MetricDefinition, values: Sequence[float], window: int = DEFAULT_TREND_WINDOW
) -> dict[str, Any]:
    """Summarise the trend of the last ``window`` values (recorded order) of one metric."""
    recent = list(values[-window:])
    slope = least_squares_line(range(len(recent)), recent)[0] if len(recent) >= 2 else 0.0
    change_pct = fitted_change_pct(recent)
    return {
        "metric_type": definition.metric_id,
        "direction": definition.direction.value,
        "trend": classify_trend(definition, recent).value,
        "slope": round(slope, 4),
        "change_pct": round(change_pct, 2) if change_pct is not None else None,
        "sample_size": len(recent),
    }


def _timed_values(readings: Sequence[Mapping[str, Any]]) -> list[tuple[float, float]]:
    """Return ``(POSIX seconds, value)`` for readings whose ``recorded_at`` parses, in order."""
    timed: list[tuple[float, float]] = []
    for reading in readings:
        try:
            moment = datetime.fromisoformat(str(reading["recorded_at"])).timestamp()
        except (KeyError, ValueError):
            continue
        timed.append((moment, float(reading["value"])))
    return timed


def forecast_summary(
    definition: MetricDefinition, readings: Sequence[Mapping[str, Any]], horizon_days: int
) -> dict[str, Any]:
    """Extrapolate one metric's recent readings (recorded order) over ``horizon_days`` days.

    Readings without a parseable ``recorded_at`` are left out. Fewer than
    ``MIN_FORECAST_READINGS`` readings, or readings spanning less than
    ``MIN_FORECAST_SPAN_DAYS``, give no predicted values.
    """
    timed = _timed_values(readings)[-FORECAST_READINGS:]
    span_days = (timed[-1][0] - timed[0][0]) / 86400.0 if timed else 0.0
    summary: dict[str, Any] = {
        "metric_type": definition.metric_id,
        "direction": definition.direction.value,
        "horizon_days": horizon_days,
        "method": FORECAST_METHOD,
        "samples_used": len(timed),
        "span_days": round(span_days, 3),
    }
    if len(timed) < MIN_FORECAST_READINGS or span_days < MIN_FORECAST_SPAN_DAYS:
        return {
            **summary,
            "predicted_values": [],
            "trend": TrendDirection.STABLE.value,
            "slope_per_day": 0.0,
            "forecast_from": None,
        }
    start = timed[0][0]
    days = [(moment - start) / 86400.0 for moment, _ in timed]
    values = [value for _, value in timed]
    slope, intercept = least_squares_line(days, values)
    predicted = [
        round(slope * (days[-1] + day) + intercept, 2) for day in range(1, horizon_days + 1)
    ]
    return {
        **summary,
        "predicted_values": predicted,
        "trend": classify_trend(definition, values).value,
        "slope_per_day": round(slope, 4),
        "forecast_from": datetime.fromtimestamp(timed[-1][0], UTC).isoformat(),
    }


def risk_from_trends(trends: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Apply the risk rule to trend summaries; see ``RISK_BASIS``."""
    assessed = [
        t
        for t in trends
        if t["direction"] != MetricDirection.NEUTRAL.value and t["sample_size"] >= 2
    ]
    declining = [t for t in assessed if t["trend"] == TrendDirection.DECLINING.value]
    share = len(declining) / len(assessed) if assessed else 0.0
    if share >= 0.8:
        level = RiskLevel.CRITICAL
    elif share >= 0.5:
        level = RiskLevel.HIGH
    elif share >= 0.3:
        level = RiskLevel.MODERATE
    else:
        level = RiskLevel.LOW
    return {
        "overall_risk": level.value,
        "factors": [
            {
                "metric": t["metric_type"],
                "risk": "elevated",
                "detail": f"declining by {abs(t['change_pct'])} % over {t['sample_size']} readings"
                if t["change_pct"] is not None
                else f"declining over {t['sample_size']} readings",
            }
            for t in declining
        ],
        "declining_share": round(share, 3),
        "metrics_assessed": len(assessed),
        "basis": RISK_BASIS,
    }
