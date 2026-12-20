# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Health analytics metric categories
"""The health-analytics categories, each with the direction its change is worded by.

The categories are the vocabulary of ``/api/v3/health-analytics``. Each one is a
:class:`~fluctara.predictive.metrics.MetricDefinition`, so trends, forecasts and wording come
from the same rules as the predictive surface
(:mod:`fluctara.predictive.trends`): a rise in a metric where lower is better reads as
declining, never as improving.

The risk rule below scores an account's recent averages against fixed thresholds. The
thresholds and weights are product design values chosen to flag what is worth a look; they
are not clinical cut-offs, and :data:`RISK_BASIS` says so wherever a level is published.
"""

from __future__ import annotations

from fluctara.predictive.metrics import MetricDefinition, MetricDirection

RISK_METHOD = "fixed_weight_rule"
"""How the risk level is produced: fixed thresholds with fixed weights."""

RISK_BASIS = (
    "Weighted count of recent averages past fixed thresholds: HRV RMSSD below 30 ms (30), "
    "resting heart rate above 85 bpm (25), stress index above 70 points (25), sleep quality "
    "below 50 points (20), coherence below 0.3 (15); summed, capped at 100, then below 20 low, "
    "from 20 moderate, from 50 high, from 80 critical. The thresholds and weights are product "
    "design values, not clinical cut-offs, and the level is not a diagnosis or a clinical risk "
    "assessment."
)
"""What the risk level is derived from, and what it is not."""

_DEFINITIONS = (
    MetricDefinition("hrv", "HRV RMSSD", "ms", MetricDirection.HIGHER_IS_BETTER, 5.0),
    MetricDefinition(
        "resting_hr", "Resting heart rate", "bpm", MetricDirection.LOWER_IS_BETTER, 3.0
    ),
    MetricDefinition(
        "sleep_quality", "Sleep quality", "points", MetricDirection.HIGHER_IS_BETTER, 5.0
    ),
    MetricDefinition("stress", "Stress index", "points", MetricDirection.LOWER_IS_BETTER, 5.0),
    MetricDefinition("focus", "Focus score", "points", MetricDirection.HIGHER_IS_BETTER, 5.0),
    MetricDefinition("coherence", "HRV coherence", "ratio", MetricDirection.HIGHER_IS_BETTER, 5.0),
    MetricDefinition(
        "blood_pressure", "Blood pressure", "mmHg", MetricDirection.LOWER_IS_BETTER, 3.0
    ),
    MetricDefinition(
        "oxygen_saturation", "Oxygen saturation", "percent", MetricDirection.HIGHER_IS_BETTER, 2.0
    ),
)

CATEGORIES: dict[str, MetricDefinition] = {d.metric_id: d for d in _DEFINITIONS}
"""Every health-analytics category, by identifier, in catalogue order."""


def category_definition(category: str) -> MetricDefinition:
    """Return the definition of ``category``.

    Parameters
    ----------
    category : str
        Metric category key used to look up its definition.

    Returns
    -------
    MetricDefinition
        Registry entry for the requested category.

    Notes
    -----
    ``KeyError`` — If the category is not one of :data:`CATEGORIES`.
    """
    return CATEGORIES[category]


__all__ = [
    "CATEGORIES",
    "RISK_BASIS",
    "RISK_METHOD",
    "category_definition",
]
