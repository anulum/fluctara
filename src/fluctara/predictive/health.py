# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Predictive Health
"""Predictive health: metrics, trends, risk assessment, cohorts, interventions, forecasting."""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class MetricType(StrEnum):
    HEART_RATE = "heart_rate"
    HRV = "hrv"
    SLEEP_SCORE = "sleep_score"
    STRESS_INDEX = "stress_index"
    EVS_SCORE = "evs_score"
    MOOD_SCORE = "mood_score"
    FOCUS_SCORE = "focus_score"
    PAIN_LEVEL = "pain_level"
    CUSTOM = "custom"


class TrendDirection(StrEnum):
    IMPROVING = "improving"
    STABLE = "stable"
    DECLINING = "declining"


class RiskLevel(StrEnum):
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    CRITICAL = "critical"


class InterventionStatus(StrEnum):
    PROPOSED = "proposed"
    ACTIVE = "active"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


@dataclass
class HealthMetric:
    metric_id: str
    user_id: str
    metric_type: str
    value: float
    unit: str = ""
    recorded_at: str = ""
    source: str = ""


@dataclass
class RiskProfile:
    user_id: str
    overall_risk: str
    factors: list[dict[str, Any]] = field(default_factory=list)
    assessed_at: str = ""


@dataclass
class Cohort:
    cohort_id: str
    name: str
    description: str = ""
    criteria: dict[str, Any] = field(default_factory=dict)
    member_ids: list[str] = field(default_factory=list)
    created_at: str = ""


@dataclass
class Intervention:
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
class HealthForecast:
    user_id: str
    metric_type: str
    horizon_days: int
    predicted_values: list[float] = field(default_factory=list)
    trend: str = "stable"
    confidence: float = 0.0
    generated_at: str = ""


@dataclass
class PopulationSummary:
    total_users: int
    risk_distribution: dict[str, int] = field(default_factory=dict)
    avg_metrics: dict[str, float] = field(default_factory=dict)
    active_interventions: int = 0
    generated_at: str = ""


_METRIC_UNITS: dict[str, str] = {
    "heart_rate": "bpm",
    "hrv": "ms",
    "sleep_score": "points",
    "stress_index": "points",
    "evs_score": "points",
    "mood_score": "points",
    "focus_score": "points",
    "pain_level": "points",
}


class PredictiveHealth:
    """In-memory predictive health: metrics, trends, risk, cohorts, interventions, forecasts."""

    def __init__(self) -> None:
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
        mid = uuid.uuid4().hex[:16]
        unit = _METRIC_UNITS.get(metric_type, "")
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
        items = self._metrics.get(user_id, [])
        if metric_type:
            items = [m for m in items if m.metric_type == metric_type]
        items = sorted(items, key=lambda m: m.recorded_at, reverse=True)[:limit]
        return [asdict(m) for m in items]

    def compute_trend(self, user_id: str, metric_type: str, window: int = 14) -> dict[str, Any]:
        items = [m for m in self._metrics.get(user_id, []) if m.metric_type == metric_type]
        items.sort(key=lambda m: m.recorded_at)
        if len(items) < 2:
            return {
                "metric_type": metric_type,
                "trend": TrendDirection.STABLE.value,
                "slope": 0.0,
                "sample_size": len(items),
            }
        recent = items[-window:]
        vals = [m.value for m in recent]
        n = len(vals)
        x_mean = (n - 1) / 2.0
        y_mean = sum(vals) / n
        num = sum((i - x_mean) * (v - y_mean) for i, v in enumerate(vals))
        den = sum((i - x_mean) ** 2 for i in range(n))
        slope = num / den if den > 0 else 0.0

        if slope > 0.05:
            trend = TrendDirection.IMPROVING.value
        elif slope < -0.05:
            trend = TrendDirection.DECLINING.value
        else:
            trend = TrendDirection.STABLE.value

        return {
            "metric_type": metric_type,
            "trend": trend,
            "slope": round(slope, 4),
            "sample_size": n,
        }

    # --- Risk assessment ---

    def assess_risk(self, user_id: str) -> RiskProfile:
        factors = []
        overall_score = 0.0
        count = 0

        for mt in MetricType:
            if mt == MetricType.CUSTOM:
                continue
            trend = self.compute_trend(user_id, mt.value)
            if trend["sample_size"] < 1:
                continue
            count += 1
            if trend["trend"] == TrendDirection.DECLINING.value:
                factors.append(
                    {
                        "metric": mt.value,
                        "risk": "elevated",
                        "detail": f"declining slope={trend['slope']}",
                    }
                )
                overall_score += 1.0
            elif trend["trend"] == TrendDirection.STABLE.value:
                overall_score += 0.3

        if count == 0:
            level = RiskLevel.LOW.value
        else:
            avg = overall_score / count
            if avg >= 0.8:
                level = RiskLevel.CRITICAL.value
            elif avg >= 0.5:
                level = RiskLevel.HIGH.value
            elif avg >= 0.3:
                level = RiskLevel.MODERATE.value
            else:
                level = RiskLevel.LOW.value

        profile = RiskProfile(
            user_id=user_id,
            overall_risk=level,
            factors=factors,
            assessed_at=datetime.now(UTC).isoformat(),
        )
        self._risks[user_id] = profile
        return profile

    def get_risk(self, user_id: str) -> dict[str, Any] | None:
        p = self._risks.get(user_id)
        return asdict(p) if p else None

    # --- Cohorts ---

    def create_cohort(
        self,
        name: str,
        description: str = "",
        criteria: dict[str, Any] | None = None,
    ) -> Cohort:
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
        c = self._cohorts.get(cohort_id)
        if not c:
            return None
        if user_id not in c.member_ids:
            c.member_ids.append(user_id)
        return asdict(c)

    def remove_from_cohort(self, cohort_id: str, user_id: str) -> dict[str, Any] | None:
        c = self._cohorts.get(cohort_id)
        if not c:
            return None
        if user_id in c.member_ids:
            c.member_ids.remove(user_id)
        return asdict(c)

    def get_cohort(self, cohort_id: str) -> dict[str, Any] | None:
        c = self._cohorts.get(cohort_id)
        return asdict(c) if c else None

    def list_cohorts(self) -> list[dict[str, Any]]:
        return [asdict(c) for c in self._cohorts.values()]

    # --- Interventions ---

    def create_intervention(
        self,
        user_id: str,
        name: str,
        description: str = "",
    ) -> Intervention:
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
        iv = self._interventions.get(intervention_id)
        if not iv:
            return None
        iv.status = InterventionStatus.ACTIVE.value
        iv.started_at = datetime.now(UTC).isoformat()
        return asdict(iv)

    def complete_intervention(
        self, intervention_id: str, effectiveness: float
    ) -> dict[str, Any] | None:
        iv = self._interventions.get(intervention_id)
        if not iv:
            return None
        iv.status = InterventionStatus.COMPLETED.value
        iv.ended_at = datetime.now(UTC).isoformat()
        iv.effectiveness = max(0.0, min(1.0, effectiveness))
        return asdict(iv)

    def cancel_intervention(self, intervention_id: str) -> dict[str, Any] | None:
        iv = self._interventions.get(intervention_id)
        if not iv:
            return None
        iv.status = InterventionStatus.CANCELLED.value
        iv.ended_at = datetime.now(UTC).isoformat()
        return asdict(iv)

    def list_interventions(
        self, user_id: str | None = None, status: str | None = None
    ) -> list[dict[str, Any]]:
        items = list(self._interventions.values())
        if user_id:
            items = [i for i in items if i.user_id == user_id]
        if status:
            items = [i for i in items if i.status == status]
        return [asdict(i) for i in items]

    def get_intervention(self, intervention_id: str) -> dict[str, Any] | None:
        iv = self._interventions.get(intervention_id)
        return asdict(iv) if iv else None

    # --- Forecasting ---

    def forecast(self, user_id: str, metric_type: str, horizon_days: int = 7) -> HealthForecast:
        items = [m for m in self._metrics.get(user_id, []) if m.metric_type == metric_type]
        items.sort(key=lambda m: m.recorded_at)

        if len(items) < 3:
            return HealthForecast(
                user_id=user_id,
                metric_type=metric_type,
                horizon_days=horizon_days,
                predicted_values=[],
                trend=TrendDirection.STABLE.value,
                confidence=0.0,
                generated_at=datetime.now(UTC).isoformat(),
            )

        vals = [m.value for m in items[-30:]]
        n = len(vals)
        x_mean = (n - 1) / 2.0
        y_mean = sum(vals) / n
        num = sum((i - x_mean) * (v - y_mean) for i, v in enumerate(vals))
        den = sum((i - x_mean) ** 2 for i in range(n))
        slope = num / den if den > 0 else 0.0
        intercept = y_mean - slope * x_mean

        predicted = [round(slope * (n + d) + intercept, 2) for d in range(horizon_days)]

        if slope > 0.05:
            trend = TrendDirection.IMPROVING.value
        elif slope < -0.05:
            trend = TrendDirection.DECLINING.value
        else:
            trend = TrendDirection.STABLE.value

        confidence = min(1.0, n / 30.0)

        fc = HealthForecast(
            user_id=user_id,
            metric_type=metric_type,
            horizon_days=horizon_days,
            predicted_values=predicted,
            trend=trend,
            confidence=round(confidence, 2),
            generated_at=datetime.now(UTC).isoformat(),
        )
        return fc

    # --- Population ---

    def population_summary(self) -> dict[str, Any]:
        all_users = set(self._metrics.keys())
        risk_dist: dict[str, int] = {"low": 0, "moderate": 0, "high": 0, "critical": 0}
        for uid in all_users:
            r = self._risks.get(uid)
            level = r.overall_risk if r else "low"
            risk_dist[level] = risk_dist.get(level, 0) + 1

        avg_metrics: dict[str, float] = {}
        for mt in MetricType:
            if mt == MetricType.CUSTOM:
                continue
            all_vals = []
            for uid_metrics in self._metrics.values():
                for m in uid_metrics:
                    if m.metric_type == mt.value:
                        all_vals.append(m.value)
            if all_vals:
                avg_metrics[mt.value] = round(sum(all_vals) / len(all_vals), 2)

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
