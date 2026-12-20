# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Predictive Health
"""Predictive health: metrics, trends, risk assessment, cohorts, interventions, forecasting.

Metrics are the registered ones (``fluctara.predictive.metrics``); trends, forecasts and the
risk rule come from ``fluctara.predictive.trends``, shared with the ORM store.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from fluctara.predictive.metrics import METRICS, metric_definition
from fluctara.predictive.trends import (
    DEFAULT_TREND_WINDOW,
    RiskLevel,
    TrendDirection,
    forecast_summary,
    risk_from_trends,
    trend_summary,
)

__all__ = [
    "Cohort",
    "HealthMetric",
    "Intervention",
    "InterventionStatus",
    "PopulationSummary",
    "PredictiveHealth",
    "RiskLevel",
    "RiskProfile",
    "TrendDirection",
]


class InterventionStatus(StrEnum):
    """Lifecycle state of an intervention."""

    PROPOSED = "proposed"
    ACTIVE = "active"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


@dataclass
class HealthMetric:
    """One recorded reading of a registered metric, with its unit."""

    metric_id: str
    user_id: str
    metric_type: str
    value: float
    unit: str = ""
    recorded_at: str = ""
    source: str = ""


@dataclass
class RiskProfile:
    """Result of the trend-based risk rule for one account."""

    user_id: str
    overall_risk: str
    factors: list[dict[str, Any]] = field(default_factory=list)
    declining_share: float = 0.0
    metrics_assessed: int = 0
    basis: str = ""
    assessed_at: str = ""


@dataclass
class Cohort:
    """A named group of accounts with selection criteria."""

    cohort_id: str
    name: str
    description: str = ""
    criteria: dict[str, Any] = field(default_factory=dict)
    member_ids: list[str] = field(default_factory=list)
    created_at: str = ""


@dataclass
class Intervention:
    """A proposed, active, completed or cancelled intervention of one account."""

    intervention_id: str
    user_id: str
    name: str
    description: str = ""
    status: str = "proposed"
    started_at: str | None = None
    ended_at: str | None = None
    effectiveness: float | None = None
    created_at: str = ""


@dataclass
class PopulationSummary:
    """Account count, risk distribution, metric means and active interventions."""

    total_users: int
    risk_distribution: dict[str, int] = field(default_factory=dict)
    avg_metrics: dict[str, float] = field(default_factory=dict)
    active_interventions: int = 0
    generated_at: str = ""


class PredictiveHealth:
    """In-memory predictive health: metrics, trends, risk, cohorts, interventions, forecasts."""

    def __init__(self) -> None:
        """Start with no metrics, risks, cohorts or interventions."""
        self._metrics: dict[str, list[HealthMetric]] = {}
        self._risks: dict[str, RiskProfile] = {}
        self._cohorts: dict[str, Cohort] = {}
        self._interventions: dict[str, Intervention] = {}

    # --- Metrics ---

    def record_metric(
        self,
        user_id: str,
        metric_type: str,
        value: float,
        source: str = "",
    ) -> HealthMetric:
        """Record a reading of a registered metric with the metric's unit.

        Parameters
        ----------
        user_id : str
            Account identifier used to scope the operation.
        metric_type : str
            Kind of measurement being recorded.
        value : float
            Input value to validate or record.
        source : str
            Origin of the supplied record.

        Returns
        -------
        HealthMetric
            Stored measurement with its source and timestamp.

        Notes
        -----
        ``ValueError`` — If ``metric_type`` is not a registered metric.
        """
        unit = metric_definition(metric_type).unit
        mid = uuid.uuid4().hex[:16]
        m = HealthMetric(
            metric_id=mid,
            user_id=user_id,
            metric_type=metric_type,
            value=value,
            unit=unit,
            source=source,
            recorded_at=datetime.now(UTC).isoformat(),
        )
        self._metrics.setdefault(user_id, []).append(m)
        return m

    def get_metrics(
        self,
        user_id: str,
        metric_type: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Return up to ``limit`` of the account's readings, newest first, optionally of a type."""
        items = self._metrics.get(user_id, [])
        if metric_type:
            items = [m for m in items if m.metric_type == metric_type]
        items = sorted(items, key=lambda m: m.recorded_at, reverse=True)[:limit]
        return [asdict(m) for m in items]

    def _values(self, user_id: str, metric_type: str) -> list[HealthMetric]:
        items = [m for m in self._metrics.get(user_id, []) if m.metric_type == metric_type]
        items.sort(key=lambda m: m.recorded_at)
        return items

    def compute_trend(
        self, user_id: str, metric_type: str, window: int = DEFAULT_TREND_WINDOW
    ) -> dict[str, Any]:
        """Summarise the trend of the account's last ``window`` readings of a registered metric.

        Parameters
        ----------
        user_id : str
            Account identifier used to scope the operation.
        metric_type : str
            Kind of measurement being recorded.
        window : int
            Number of recent observations used for the trend.

        Returns
        -------
        dict[str, Any]
            Summary of recent values in the requested trend window.

        Notes
        -----
        ``ValueError`` — If ``metric_type`` is not a registered metric.
        """
        definition = metric_definition(metric_type)
        values = [m.value for m in self._values(user_id, metric_type)]
        return trend_summary(definition, values, window)

    # --- Risk assessment ---

    def assess_risk(self, user_id: str) -> RiskProfile:
        """Apply the trend-based risk rule to the account and keep the result."""
        rule = risk_from_trends([self.compute_trend(user_id, metric_id) for metric_id in METRICS])
        profile = RiskProfile(
            user_id=user_id,
            overall_risk=rule["overall_risk"],
            factors=rule["factors"],
            declining_share=rule["declining_share"],
            metrics_assessed=rule["metrics_assessed"],
            basis=rule["basis"],
            assessed_at=datetime.now(UTC).isoformat(),
        )
        self._risks[user_id] = profile
        return profile

    def get_risk(self, user_id: str) -> dict[str, Any] | None:
        """Return the account's last risk result, or ``None`` before an assessment."""
        p = self._risks.get(user_id)
        return asdict(p) if p else None

    # --- Cohorts ---

    def create_cohort(
        self,
        name: str,
        description: str = "",
        criteria: dict[str, Any] | None = None,
    ) -> Cohort:
        """Create an empty cohort with a name, description and criteria."""
        cid = uuid.uuid4().hex[:12]
        c = Cohort(
            cohort_id=cid,
            name=name,
            description=description,
            criteria=criteria or {},
            created_at=datetime.now(UTC).isoformat(),
        )
        self._cohorts[cid] = c
        return c

    def add_to_cohort(self, cohort_id: str, user_id: str) -> dict[str, Any] | None:
        """Add an account to a cohort once; ``None`` when the cohort does not exist."""
        c = self._cohorts.get(cohort_id)
        if not c:
            return None
        if user_id not in c.member_ids:
            c.member_ids.append(user_id)
        return asdict(c)

    def remove_from_cohort(self, cohort_id: str, user_id: str) -> dict[str, Any] | None:
        """Remove an account from a cohort; ``None`` when the cohort does not exist."""
        c = self._cohorts.get(cohort_id)
        if not c:
            return None
        if user_id in c.member_ids:
            c.member_ids.remove(user_id)
        return asdict(c)

    def get_cohort(self, cohort_id: str) -> dict[str, Any] | None:
        """Return a cohort with its member ids, or ``None`` when it does not exist."""
        c = self._cohorts.get(cohort_id)
        return asdict(c) if c else None

    def list_cohorts(self) -> list[dict[str, Any]]:
        """Return every cohort with its member ids."""
        return [asdict(c) for c in self._cohorts.values()]

    # --- Interventions ---

    def create_intervention(
        self,
        user_id: str,
        name: str,
        description: str = "",
    ) -> Intervention:
        """Propose an intervention for an account."""
        iid = uuid.uuid4().hex[:12]
        iv = Intervention(
            intervention_id=iid,
            user_id=user_id,
            name=name,
            description=description,
            status=InterventionStatus.PROPOSED.value,
            created_at=datetime.now(UTC).isoformat(),
        )
        self._interventions[iid] = iv
        return iv

    def start_intervention(self, intervention_id: str) -> dict[str, Any] | None:
        """Mark an intervention active; ``None`` when it does not exist."""
        iv = self._interventions.get(intervention_id)
        if not iv:
            return None
        iv.status = InterventionStatus.ACTIVE.value
        iv.started_at = datetime.now(UTC).isoformat()
        return asdict(iv)

    def complete_intervention(
        self, intervention_id: str, effectiveness: float
    ) -> dict[str, Any] | None:
        """Complete an intervention, effectiveness clamped to 0-1; ``None`` when it is missing."""
        iv = self._interventions.get(intervention_id)
        if not iv:
            return None
        iv.status = InterventionStatus.COMPLETED.value
        iv.ended_at = datetime.now(UTC).isoformat()
        iv.effectiveness = max(0.0, min(1.0, effectiveness))
        return asdict(iv)

    def cancel_intervention(self, intervention_id: str) -> dict[str, Any] | None:
        """Cancel an intervention; ``None`` when it does not exist."""
        iv = self._interventions.get(intervention_id)
        if not iv:
            return None
        iv.status = InterventionStatus.CANCELLED.value
        iv.ended_at = datetime.now(UTC).isoformat()
        return asdict(iv)

    def list_interventions(
        self, user_id: str | None = None, status: str | None = None
    ) -> list[dict[str, Any]]:
        """Return interventions, optionally of one account and in one status."""
        items = list(self._interventions.values())
        if user_id:
            items = [i for i in items if i.user_id == user_id]
        if status:
            items = [i for i in items if i.status == status]
        return [asdict(i) for i in items]

    def get_intervention(self, intervention_id: str) -> dict[str, Any] | None:
        """Return an intervention, or ``None`` when it does not exist."""
        iv = self._interventions.get(intervention_id)
        return asdict(iv) if iv else None

    # --- Forecasting ---

    def forecast(self, user_id: str, metric_type: str, horizon_days: int = 7) -> dict[str, Any]:
        """Extrapolate the account's recent readings of a registered metric over ``horizon_days``.

        Parameters
        ----------
        user_id : str
            Account identifier used to scope the operation.
        metric_type : str
            Kind of measurement being recorded.
        horizon_days : int
            Number of days covered by the forecast.

        Returns
        -------
        dict[str, Any]
            Predictions across the requested horizon.

        Notes
        -----
        ``ValueError`` — If ``metric_type`` is not a registered metric.
        """
        definition = metric_definition(metric_type)
        readings = [asdict(m) for m in self._values(user_id, metric_type)]
        return {"user_id": user_id, **forecast_summary(definition, readings, horizon_days)}

    # --- Population ---

    def population_summary(self) -> dict[str, Any]:
        """Return account count, risk distribution, metric means and active interventions."""
        all_users = set(self._metrics.keys())
        risk_dist: dict[str, int] = {level.value: 0 for level in RiskLevel}
        for uid in all_users:
            r = self._risks.get(uid)
            level = r.overall_risk if r else "low"
            risk_dist[level] = risk_dist.get(level, 0) + 1

        avg_metrics: dict[str, float] = {}
        for metric_id in METRICS:
            all_vals = [
                m.value
                for uid_metrics in self._metrics.values()
                for m in uid_metrics
                if m.metric_type == metric_id
            ]
            if all_vals:
                avg_metrics[metric_id] = round(sum(all_vals) / len(all_vals), 2)

        active_iv = sum(
            1 for i in self._interventions.values() if i.status == InterventionStatus.ACTIVE.value
        )

        ps = PopulationSummary(
            total_users=len(all_users),
            risk_distribution=risk_dist,
            avg_metrics=avg_metrics,
            active_interventions=active_iv,
            generated_at=datetime.now(UTC).isoformat(),
        )
        return asdict(ps)
