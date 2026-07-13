# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Predictive Health Store
"""ORM-backed predictive health store — persists metrics, risks, cohorts, interventions."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin
from fluctara.predictive.health import (
    _METRIC_UNITS,
    MetricType,
    RiskLevel,
    TrendDirection,
)


class ORMPredictiveHealthStore(PersistentEngineMixin):
    """Predictive health store with persistent storage.

    Stores health metrics, risk profiles, cohorts, and interventions.
    """

    _engine_name = "predictive"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    # --- Metrics ---

    def record_metric(
        self,
        user_id: str,
        metric_type: str,
        value: float,
        source: str = "",
    ) -> dict[str, Any]:
        mid = uuid.uuid4().hex[:16]
        data = {
            "metric_id": mid,
            "user_id": user_id,
            "metric_type": metric_type,
            "value": value,
            "unit": _METRIC_UNITS.get(metric_type, ""),
            "source": source,
            "recorded_at": datetime.now(UTC).isoformat(),
        }
        self._store("metric", mid, data, user_id=user_id)
        return data

    def get_metrics(
        self,
        user_id: str,
        metric_type: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        items = self._list_entities("metric", user_id=user_id, limit=limit)
        if metric_type:
            items = [m for m in items if m.get("metric_type") == metric_type]
        return items

    # --- Trends ---

    def compute_trend(self, user_id: str, metric_type: str, window: int = 14) -> dict[str, Any]:
        all_metrics = self._list_entities("metric", user_id=user_id)
        items = [m for m in all_metrics if m.get("metric_type") == metric_type]
        items.sort(key=lambda m: m.get("recorded_at", ""))
        if len(items) < 2:
            return {
                "metric_type": metric_type,
                "trend": TrendDirection.STABLE.value,
                "slope": 0.0,
                "sample_size": len(items),
            }
        recent = items[-window:]
        vals = [m["value"] for m in recent]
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

    # --- Risk ---

    def assess_risk(self, user_id: str) -> dict[str, Any]:
        factors: list[dict[str, Any]] = []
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

        data = {
            "user_id": user_id,
            "overall_risk": level,
            "factors": factors,
            "assessed_at": datetime.now(UTC).isoformat(),
        }
        self._store("risk_profile", user_id, data, user_id=user_id)
        return data

    def get_risk(self, user_id: str) -> dict[str, Any] | None:
        return self._load("risk_profile", user_id)

    def set_risk_profile(
        self,
        user_id: str,
        overall_risk: str,
        factors: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        data = {
            "user_id": user_id,
            "overall_risk": overall_risk,
            "factors": factors or [],
            "assessed_at": datetime.now(UTC).isoformat(),
        }
        self._store("risk_profile", user_id, data, user_id=user_id)
        return data

    def get_risk_profile(self, user_id: str) -> dict[str, Any] | None:
        return self._load("risk_profile", user_id)

    # --- Cohorts ---

    def create_cohort(
        self,
        name: str,
        description: str = "",
        criteria: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        cid = uuid.uuid4().hex[:12]
        data = {
            "cohort_id": cid,
            "name": name,
            "description": description,
            "criteria": criteria or {},
            "member_ids": [],
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("cohort", cid, data)
        return data

    def list_cohorts(self) -> list[dict[str, Any]]:
        return self._list_entities("cohort")

    def get_cohort(self, cohort_id: str) -> dict[str, Any] | None:
        return self._load("cohort", cohort_id)

    def add_to_cohort(self, cohort_id: str, user_id: str) -> dict[str, Any] | None:
        c = self._load("cohort", cohort_id)
        if not c:
            return None
        members = c.get("member_ids", [])
        if user_id not in members:
            members.append(user_id)
            c["member_ids"] = members
        self._store("cohort", cohort_id, c)
        return c

    def remove_from_cohort(self, cohort_id: str, user_id: str) -> dict[str, Any] | None:
        c = self._load("cohort", cohort_id)
        if not c:
            return None
        members = c.get("member_ids", [])
        if user_id in members:
            members.remove(user_id)
            c["member_ids"] = members
        self._store("cohort", cohort_id, c)
        return c

    # --- Interventions ---

    def create_intervention(
        self,
        user_id: str,
        name: str,
        description: str = "",
    ) -> dict[str, Any]:
        iid = uuid.uuid4().hex[:12]
        data = {
            "intervention_id": iid,
            "user_id": user_id,
            "name": name,
            "description": description,
            "status": "proposed",
            "started_at": None,
            "ended_at": None,
            "effectiveness": None,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("intervention", iid, data, user_id=user_id)
        return data

    def _load_intervention(
        self, intervention_id: str, user_id: str | None
    ) -> dict[str, Any] | None:
        """Load an intervention, owner-scoped when a caller is supplied.

        A route passes the authenticated caller, so a foreign or unknown id
        folds into the same ``None`` a missing one gives — no cross-user read or
        mutation, and no existence oracle. An in-process caller may omit the
        owner (trusted direct use).
        """
        if user_id is not None:
            return self._load_owned("intervention", intervention_id, user_id)
        return self._load("intervention", intervention_id)

    def get_intervention(
        self, intervention_id: str, user_id: str | None = None
    ) -> dict[str, Any] | None:
        return self._load_intervention(intervention_id, user_id)

    def list_interventions(
        self, user_id: str | None = None, status: str | None = None
    ) -> list[dict[str, Any]]:
        if user_id:
            items = self._list_entities("intervention", user_id=user_id)
        else:
            items = self._list_entities("intervention")
        if status:
            items = [i for i in items if i.get("status") == status]
        return items

    def start_intervention(
        self, intervention_id: str, user_id: str | None = None
    ) -> dict[str, Any] | None:
        iv = self._load_intervention(intervention_id, user_id)
        if not iv:
            return None
        iv["status"] = "active"
        iv["started_at"] = datetime.now(UTC).isoformat()
        self._store(
            "intervention",
            intervention_id,
            iv,
            user_id=iv.get("user_id"),
        )
        return iv

    def complete_intervention(
        self, intervention_id: str, effectiveness: float, user_id: str | None = None
    ) -> dict[str, Any] | None:
        iv = self._load_intervention(intervention_id, user_id)
        if not iv:
            return None
        iv["status"] = "completed"
        iv["ended_at"] = datetime.now(UTC).isoformat()
        iv["effectiveness"] = max(0.0, min(1.0, effectiveness))
        self._store(
            "intervention",
            intervention_id,
            iv,
            user_id=iv.get("user_id"),
        )
        return iv

    def cancel_intervention(
        self, intervention_id: str, user_id: str | None = None
    ) -> dict[str, Any] | None:
        iv = self._load_intervention(intervention_id, user_id)
        if not iv:
            return None
        iv["status"] = "cancelled"
        iv["ended_at"] = datetime.now(UTC).isoformat()
        self._store(
            "intervention",
            intervention_id,
            iv,
            user_id=iv.get("user_id"),
        )
        return iv

    def get_interventions(self, user_id: str) -> list[dict[str, Any]]:
        return self._list_entities("intervention", user_id=user_id)

    # --- Forecasting ---

    def forecast(
        self,
        user_id: str,
        metric_type: str,
        horizon_days: int = 7,
    ) -> dict[str, Any]:
        all_metrics = self._list_entities("metric", user_id=user_id)
        items = [m for m in all_metrics if m.get("metric_type") == metric_type]
        items.sort(key=lambda m: m.get("recorded_at", ""))

        now = datetime.now(UTC).isoformat()

        if len(items) < 3:
            return {
                "user_id": user_id,
                "metric_type": metric_type,
                "horizon_days": horizon_days,
                "predicted_values": [],
                "trend": TrendDirection.STABLE.value,
                "confidence": 0.0,
                "generated_at": now,
            }

        vals = [m["value"] for m in items[-30:]]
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

        return {
            "user_id": user_id,
            "metric_type": metric_type,
            "horizon_days": horizon_days,
            "predicted_values": predicted,
            "trend": trend,
            "confidence": round(confidence, 2),
            "generated_at": now,
        }

    # --- Population ---

    def population_summary(self) -> dict[str, Any]:
        all_metrics = self._list_entities("metric")
        user_ids = {m["user_id"] for m in all_metrics}
        risk_dist: dict[str, int] = {
            "low": 0,
            "moderate": 0,
            "high": 0,
            "critical": 0,
        }
        for uid in user_ids:
            r = self._load("risk_profile", uid)
            level = r["overall_risk"] if r else "low"
            risk_dist[level] = risk_dist.get(level, 0) + 1

        avg_metrics: dict[str, float] = {}
        for mt in MetricType:
            if mt == MetricType.CUSTOM:
                continue
            vals = [m["value"] for m in all_metrics if m.get("metric_type") == mt.value]
            if vals:
                avg_metrics[mt.value] = round(sum(vals) / len(vals), 2)

        all_interventions = self._list_entities("intervention")
        active_iv = sum(1 for i in all_interventions if i.get("status") == "active")

        return {
            "total_users": len(user_ids),
            "risk_distribution": risk_dist,
            "avg_metrics": avg_metrics,
            "active_interventions": active_iv,
            "generated_at": datetime.now(UTC).isoformat(),
        }
