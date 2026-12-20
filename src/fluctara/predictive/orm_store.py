# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Predictive Health Store
"""ORM-backed predictive health store — persists metrics, risks, cohorts, interventions.

Metrics are the registered ones (``fluctara.predictive.metrics``); trends, forecasts and the
risk rule come from ``fluctara.predictive.trends``, shared with the in-memory store. Trends,
forecasts, risk and population statistics read every stored reading, not a capped listing.
"""

from __future__ import annotations

import math
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin
from fluctara.predictive.metrics import METRICS, metric_definition
from fluctara.predictive.trends import (
    DEFAULT_TREND_WINDOW,
    RiskLevel,
    forecast_summary,
    risk_from_trends,
    trend_summary,
)


class ORMPredictiveHealthStore(PersistentEngineMixin):
    """Predictive health store with persistent storage.

    Stores health metrics, risk profiles, cohorts, and interventions.
    """

    _engine_name = "predictive"

    _seal_at_rest = True

    """These rows describe a person's body or mind; they are sealed at rest."""

    def __init__(self, db: Session | None = None):
        """Bind the store to ``db``, or to the default persistence when ``None``."""
        self._init_persistent(db)

    # --- Metrics ---

    def record_metric(
        self,
        user_id: str,
        metric_type: str,
        value: float,
        source: str = "",
    ) -> dict[str, Any]:
        """Store a reading of a registered metric with the metric's unit.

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
        dict[str, Any]
            Recorded metric and its identifying fields.

        Raises
        ------
        ValueError
            If ``metric_type`` is not a registered metric or ``value`` is non-finite/boolean.
        """
        if isinstance(value, bool) or not math.isfinite(value):
            raise ValueError("Metric value must be a finite number")
        unit = metric_definition(metric_type).unit
        mid = uuid.uuid4().hex[:16]
        data = {
            "metric_id": mid,
            "user_id": user_id,
            "metric_type": metric_type,
            "value": value,
            "unit": unit,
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
        """Return up to ``limit`` of the account's readings, newest first, optionally of one type.

        The type filter applies before the limit, so older readings of the type are not hidden
        by newer readings of other types.
        """
        items = self._list_entities("metric", user_id=user_id, limit=None)
        if metric_type:
            items = [m for m in items if m.get("metric_type") == metric_type]
        items.sort(key=lambda m: str(m.get("recorded_at", "")), reverse=True)
        return items[:limit]

    def _readings(self, user_id: str, metric_type: str) -> list[dict[str, Any]]:
        items = [
            m
            for m in self._list_entities("metric", user_id=user_id, limit=None)
            if m.get("metric_type") == metric_type
        ]
        items.sort(key=lambda m: str(m.get("recorded_at", "")))
        return items

    # --- Trends ---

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
            Trend over the selected window of measurements.

        Notes
        -----
        ``ValueError`` — If ``metric_type`` is not a registered metric.
        """
        definition = metric_definition(metric_type)
        values = [float(m["value"]) for m in self._readings(user_id, metric_type)]
        return trend_summary(definition, values, window)

    # --- Risk ---

    def assess_risk(self, user_id: str) -> dict[str, Any]:
        """Apply the trend-based risk rule to the account and store the result."""
        rule = risk_from_trends([self.compute_trend(user_id, metric_id) for metric_id in METRICS])
        data = {"user_id": user_id, **rule, "assessed_at": datetime.now(UTC).isoformat()}
        self._store("risk_profile", user_id, data, user_id=user_id)
        return data

    def get_risk(self, user_id: str) -> dict[str, Any] | None:
        """Return the account's stored risk result, or ``None`` before an assessment."""
        return self._load("risk_profile", user_id)

    def set_risk_profile(
        self,
        user_id: str,
        overall_risk: str,
        factors: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Store a risk profile given by the caller for an account."""
        data = {
            "user_id": user_id,
            "overall_risk": overall_risk,
            "factors": factors or [],
            "assessed_at": datetime.now(UTC).isoformat(),
        }
        self._store("risk_profile", user_id, data, user_id=user_id)
        return data

    def get_risk_profile(self, user_id: str) -> dict[str, Any] | None:
        """Return the account's stored risk profile, or ``None`` when none exists."""
        return self._load("risk_profile", user_id)

    # --- Cohorts ---

    def create_cohort(
        self,
        name: str,
        description: str = "",
        criteria: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Store an empty cohort with a name, description and criteria."""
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
        """Return every stored cohort with its member ids."""
        return self._list_entities("cohort", limit=None)

    def get_cohort(self, cohort_id: str) -> dict[str, Any] | None:
        """Return a cohort with its member ids, or ``None`` when it does not exist."""
        return self._load("cohort", cohort_id)

    def add_to_cohort(self, cohort_id: str, user_id: str) -> dict[str, Any] | None:
        """Atomically add an account to a cohort once; ``None`` when the cohort does not exist."""

        def _add(c: dict[str, Any]) -> dict[str, Any]:
            members = list(c.get("member_ids", []))
            if user_id not in members:
                members.append(user_id)
                c["member_ids"] = members
            return c

        return self._mutate("cohort", cohort_id, _add)

    def remove_from_cohort(self, cohort_id: str, user_id: str) -> dict[str, Any] | None:
        """Atomically remove an account from a cohort; ``None`` when the cohort does not exist."""

        def _remove(c: dict[str, Any]) -> dict[str, Any]:
            members = list(c.get("member_ids", []))
            if user_id in members:
                members.remove(user_id)
                c["member_ids"] = members
            return c

        return self._mutate("cohort", cohort_id, _remove)

    # --- Interventions ---

    def create_intervention(
        self,
        user_id: str,
        name: str,
        description: str = "",
    ) -> dict[str, Any]:
        """Store a proposed intervention owned by an account."""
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
        """Return an intervention, owner-scoped when ``user_id`` is given; ``None`` otherwise."""
        return self._load_intervention(intervention_id, user_id)

    def list_interventions(
        self, user_id: str | None = None, status: str | None = None
    ) -> list[dict[str, Any]]:
        """Return every intervention, optionally of one account and in one status."""
        items = self._list_entities("intervention", user_id=user_id or None, limit=None)
        if status:
            items = [i for i in items if i.get("status") == status]
        return items

    def _mutate_intervention(
        self,
        intervention_id: str,
        user_id: str | None,
        updater: Callable[[dict[str, Any]], dict[str, Any]],
    ) -> dict[str, Any] | None:
        if self._load_intervention(intervention_id, user_id) is None:
            return None
        return self._mutate("intervention", intervention_id, updater)

    def start_intervention(
        self, intervention_id: str, user_id: str | None = None
    ) -> dict[str, Any] | None:
        """Atomically mark an intervention active (owner-scoped when ``user_id`` is given)."""

        def _start(iv: dict[str, Any]) -> dict[str, Any]:
            iv["status"] = "active"
            iv["started_at"] = datetime.now(UTC).isoformat()
            return iv

        return self._mutate_intervention(intervention_id, user_id, _start)

    def complete_intervention(
        self, intervention_id: str, effectiveness: float, user_id: str | None = None
    ) -> dict[str, Any] | None:
        """Atomically complete an intervention, effectiveness clamped to 0–1 (finite only).

        Parameters
        ----------
        intervention_id : str
            Identifier of the intervention being completed.
        effectiveness : float
            Reported outcome of the completed intervention.
        user_id : str | None
            Account identifier used to scope the operation.

        Returns
        -------
        dict[str, Any] | None
            Completed intervention with bounded effectiveness, or ``None`` if unavailable.

        Raises
        ------
        ValueError
            If ``effectiveness`` is boolean or non-finite (``NaN`` / ``±inf``).
        """
        if isinstance(effectiveness, bool) or not math.isfinite(effectiveness):
            raise ValueError("Effectiveness must be a finite number")
        clamped = max(0.0, min(1.0, float(effectiveness)))

        def _complete(iv: dict[str, Any]) -> dict[str, Any]:
            iv["status"] = "completed"
            iv["ended_at"] = datetime.now(UTC).isoformat()
            iv["effectiveness"] = clamped
            return iv

        return self._mutate_intervention(intervention_id, user_id, _complete)

    def cancel_intervention(
        self, intervention_id: str, user_id: str | None = None
    ) -> dict[str, Any] | None:
        """Atomically cancel an intervention, owner-scoped when ``user_id`` is given."""

        def _cancel(iv: dict[str, Any]) -> dict[str, Any]:
            iv["status"] = "cancelled"
            iv["ended_at"] = datetime.now(UTC).isoformat()
            return iv

        return self._mutate_intervention(intervention_id, user_id, _cancel)

    def get_interventions(self, user_id: str) -> list[dict[str, Any]]:
        """Return every intervention owned by an account."""
        return self._list_entities("intervention", user_id=user_id, limit=None)

    # --- Forecasting ---

    def forecast(
        self,
        user_id: str,
        metric_type: str,
        horizon_days: int = 7,
    ) -> dict[str, Any]:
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
            Forecast values for the requested horizon.

        Notes
        -----
        ``ValueError`` — If ``metric_type`` is not a registered metric.
        """
        definition = metric_definition(metric_type)
        readings = self._readings(user_id, metric_type)
        return {"user_id": user_id, **forecast_summary(definition, readings, horizon_days)}

    # --- Population ---

    def population_summary(self) -> dict[str, Any]:
        """Return account count, risk distribution, metric means and active interventions."""
        all_metrics = self._list_entities("metric", limit=None)
        user_ids = {m["user_id"] for m in all_metrics}
        risk_dist: dict[str, int] = {level.value: 0 for level in RiskLevel}
        for uid in user_ids:
            r = self._load("risk_profile", uid)
            level = r["overall_risk"] if r else "low"
            risk_dist[level] = risk_dist.get(level, 0) + 1

        avg_metrics: dict[str, float] = {}
        for metric_id in METRICS:
            vals = [m["value"] for m in all_metrics if m.get("metric_type") == metric_id]
            if vals:
                avg_metrics[metric_id] = round(sum(vals) / len(vals), 2)

        all_interventions = self._list_entities("intervention", limit=None)
        active_iv = sum(1 for i in all_interventions if i.get("status") == "active")

        return {
            "total_users": len(user_ids),
            "risk_distribution": risk_dist,
            "avg_metrics": avg_metrics,
            "active_interventions": active_iv,
            "generated_at": datetime.now(UTC).isoformat(),
        }
