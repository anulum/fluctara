# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Predictive Health Metric Registry
"""The health metrics predictive health records, with each metric's unit and direction.

One registry serves the metric catalogue, the validation of recorded metrics, the unit
stored with a reading, the wording of trends and forecasts, the risk rule and the
population averages. Directions and significant-change thresholds follow the continuous
monitor (``fluctara.intelligence.monitor``): higher HRV and coherence read as improving,
lower heart rate and stress read as improving, and a change of 5 % (3 % for heart rate)
over the analysed readings is significant. A direction words a trend; it is not a
clinical judgement of any single value.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from fluctara.refusals import RequestRefusal


class MetricDirection(StrEnum):
    """Which way a metric's change is worded as improving."""

    HIGHER_IS_BETTER = "higher_is_better"
    LOWER_IS_BETTER = "lower_is_better"
    NEUTRAL = "neutral"


@dataclass(frozen=True)
class MetricDefinition:
    """One recordable metric.

    Attributes
    ----------
    metric_id : str
        Identifier used on the wire and in storage.
    name : str
        Display name.
    unit : str
        Unit stored with every reading.
    direction : MetricDirection
        How a significant rise or fall is worded; neutral metrics rise and fall.
    significant_change_pct : float
        Smallest fitted change over the analysed readings, as a percentage of their mean,
        that counts as a trend.
    """

    metric_id: str
    name: str
    unit: str
    direction: MetricDirection
    significant_change_pct: float


_DEFINITIONS = (
    MetricDefinition("evs_score", "EVS score", "points", MetricDirection.HIGHER_IS_BETTER, 5.0),
    MetricDefinition("hrv_rmssd", "HRV RMSSD", "ms", MetricDirection.HIGHER_IS_BETTER, 5.0),
    MetricDefinition(
        "hrv_coherence", "HRV coherence", "ratio", MetricDirection.HIGHER_IS_BETTER, 5.0
    ),
    MetricDefinition("heart_rate", "Heart rate", "bpm", MetricDirection.LOWER_IS_BETTER, 3.0),
    MetricDefinition("sleep_score", "Sleep score", "points", MetricDirection.HIGHER_IS_BETTER, 5.0),
    MetricDefinition(
        "stress_index", "Stress index", "points", MetricDirection.LOWER_IS_BETTER, 5.0
    ),
    MetricDefinition("mood_score", "Mood score", "points", MetricDirection.HIGHER_IS_BETTER, 5.0),
    MetricDefinition("focus_score", "Focus score", "points", MetricDirection.HIGHER_IS_BETTER, 5.0),
    MetricDefinition("pain_level", "Pain level", "points", MetricDirection.LOWER_IS_BETTER, 5.0),
    MetricDefinition(
        "session_duration", "Session duration", "seconds", MetricDirection.NEUTRAL, 5.0
    ),
    MetricDefinition("adaptation_count", "Adaptations", "count", MetricDirection.NEUTRAL, 5.0),
)

#: Every recordable metric, by identifier, in catalogue order.
METRICS: dict[str, MetricDefinition] = {d.metric_id: d for d in _DEFINITIONS}


def metric_definition(metric_id: str) -> MetricDefinition:
    """Return the registered metric ``metric_id``.

    Parameters
    ----------
    metric_id : str
        Metric key to resolve in the registry.

    Returns
    -------
    MetricDefinition
        Registered definition of the metric.

    Raises
    ------
    RequestRefusal
        If no metric with this identifier is registered; the message lists the valid ones.
    """
    definition = METRICS.get(metric_id)
    if definition is None:
        raise RequestRefusal(f"Unknown metric type: {metric_id}. Known: {', '.join(METRICS)}")
    return definition


def metric_catalogue() -> list[dict[str, str]]:
    """Return the registry as wire records: identifier, name, unit and direction."""
    return [
        {"id": d.metric_id, "name": d.name, "unit": d.unit, "direction": d.direction.value}
        for d in METRICS.values()
    ]
