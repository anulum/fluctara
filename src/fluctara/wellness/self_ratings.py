# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wellness self-ratings
"""Self-ratings on a 0–10 scale: which way each one improves, its trend and its extrapolation.

Trends and extrapolations use the predictive-health rules in :mod:`fluctara.predictive.trends`,
so rising stress is worded ``declining`` wherever it is analysed. A rating this registry does
not know is neutral: its changes are worded ``rising`` or ``falling``. An extrapolation is a
least-squares line over the account's own recorded ratings, clamped to the 0–10 scale; with
too few ratings, or ratings spanning less than a day, there is none.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from fluctara.predictive.metrics import MetricDefinition, MetricDirection
from fluctara.predictive.trends import classify_trend, fitted_change_pct, forecast_summary

SCALE_MIN = 0.0
"""Lowest self-rating."""

SCALE_MAX = 10.0
"""Highest self-rating."""

SIGNIFICANT_CHANGE_PCT = 10.0
"""Fitted change, as a percentage of the mean, that counts as a trend for a self-rating."""

_UNIT = "rating 0-10"

SELF_RATINGS: dict[str, MetricDefinition] = {
    d.metric_id: d
    for d in (
        MetricDefinition(
            "mood", "Mood", _UNIT, MetricDirection.HIGHER_IS_BETTER, SIGNIFICANT_CHANGE_PCT
        ),
        MetricDefinition(
            "happiness",
            "Happiness",
            _UNIT,
            MetricDirection.HIGHER_IS_BETTER,
            SIGNIFICANT_CHANGE_PCT,
        ),
        MetricDefinition(
            "energy", "Energy", _UNIT, MetricDirection.HIGHER_IS_BETTER, SIGNIFICANT_CHANGE_PCT
        ),
        MetricDefinition(
            "focus", "Focus", _UNIT, MetricDirection.HIGHER_IS_BETTER, SIGNIFICANT_CHANGE_PCT
        ),
        MetricDefinition(
            "sleep_quality",
            "Sleep quality",
            _UNIT,
            MetricDirection.HIGHER_IS_BETTER,
            SIGNIFICANT_CHANGE_PCT,
        ),
        MetricDefinition(
            "productivity",
            "Productivity",
            _UNIT,
            MetricDirection.HIGHER_IS_BETTER,
            SIGNIFICANT_CHANGE_PCT,
        ),
        MetricDefinition(
            "stress", "Stress", _UNIT, MetricDirection.LOWER_IS_BETTER, SIGNIFICANT_CHANGE_PCT
        ),
        MetricDefinition(
            "anxiety", "Anxiety", _UNIT, MetricDirection.LOWER_IS_BETTER, SIGNIFICANT_CHANGE_PCT
        ),
    )
}
"""Known self-ratings by identifier."""


def rating_definition(metric_id: str) -> MetricDefinition:
    """Return the definition of ``metric_id``, or a neutral one for an unknown rating."""
    known = SELF_RATINGS.get(metric_id)
    if known is not None:
        return known
    return MetricDefinition(
        metric_id, metric_id, _UNIT, MetricDirection.NEUTRAL, SIGNIFICANT_CHANGE_PCT
    )


def rating_trend(metric_id: str, values: Sequence[float]) -> dict[str, Any]:
    """Return the trend of ``values`` (recorded order) of one rating.

    ``trend`` is ``improving``/``declining`` for a rating with a direction, ``rising``/
    ``falling`` for a neutral one, ``stable`` below :data:`SIGNIFICANT_CHANGE_PCT`, and
    ``insufficient_data`` with fewer than two values.
    """
    definition = rating_definition(metric_id)
    change_pct = fitted_change_pct(values)
    return {
        "metric": metric_id,
        "direction": definition.direction.value,
        "trend": classify_trend(definition, values).value
        if len(values) >= 2
        else "insufficient_data",
        "change_pct": None if change_pct is None else round(change_pct, 2),
        "sample_size": len(values),
    }


def rating_extrapolation(
    metric_id: str, readings: Sequence[Mapping[str, Any]], days: int
) -> dict[str, Any]:
    """Extrapolate one rating from ``readings`` (``timestamp`` and ``value``) over ``days`` days.

    Returns the forecast summary of :func:`fluctara.predictive.trends.forecast_summary` with
    ``predicted_values`` clamped to the 0–10 scale and ``basis`` naming what the values are.
    """
    timed = [{"recorded_at": r["timestamp"], "value": r["value"]} for r in readings]
    summary = forecast_summary(rating_definition(metric_id), timed, days)
    summary["predicted_values"] = [
        min(SCALE_MAX, max(SCALE_MIN, value)) for value in summary["predicted_values"]
    ]
    summary["basis"] = (
        "Extrapolated from your own recorded ratings and clamped to 0-10; not a clinical "
        "forecast. Empty until at least 3 ratings span a day."
    )
    return summary
