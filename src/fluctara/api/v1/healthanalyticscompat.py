# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Predictive Health Analytics Standalone Compatibility (Batch C)
"""Standalone-compatible /api/v3/health-analytics/* routes.

Ports the 21 routes exposed by `add_phase58_endpoints.py` in the CCW
standalone application — predictive health metrics, risk assessment,
cohort management, intervention tracking, forecasting, and population
summary.

Closed-form linear regression for trends and forecasts; risk scoring is
rule-based on recent metric averages.

**Authorisation (lead first):**
- Per-user data (metrics, risk profile, forecasts) is confined to the bearer-
  token subject — the ``{path_user_id}`` segment is vestigial and ignored, so a
  caller only ever reads or writes their own.
- Cohorts and interventions are confined to their creator (side owner tables), so
  no caller can read another researcher's cohort membership / criteria, enumerate
  foreign objects, or tamper with them by id.
- **Residual (architectural):** the cohort ``summary`` and intervention
  ``effectiveness`` aggregates still read the metrics / risk profiles of whichever
  ``user_ids`` the *owner* names, and singleton member lists are contract-locked —
  so the owner can infer a named user's derived health data (risk level, focus
  delta). Closing this needs a participant-consent / researcher-role model (a
  rebuild, like the enterprise surface), not request scoping; tracked in the E2E
  ledger. ``population/summary``, ``risk/distribution`` and ``status`` likewise
  expose platform-wide aggregate counts by the ported single-user design.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from threading import RLock
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id

try:
    from fluctara_engine import py_linear_slope as _rust_linear_slope
    from fluctara_engine import py_predict_linear as _rust_predict_linear

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False

router = APIRouter(prefix="/api/v3/health-analytics", tags=["health-analytics"])


class MetricCategory(StrEnum):
    HRV = "hrv"
    RESTING_HR = "resting_hr"
    SLEEP_QUALITY = "sleep_quality"
    STRESS = "stress"
    FOCUS = "focus"
    COHERENCE = "coherence"
    BLOOD_PRESSURE = "blood_pressure"
    OXYGEN_SATURATION = "oxygen_saturation"


class CohortType(StrEnum):
    RESEARCH = "research"
    CLINICAL = "clinical"
    WELLNESS = "wellness"
    DEMOGRAPHIC = "demographic"


class InterventionStatus(StrEnum):
    ACTIVE = "active"
    COMPLETED = "completed"
    PAUSED = "paused"
    CANCELLED = "cancelled"


class RiskLevel(StrEnum):
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    CRITICAL = "critical"


class RecordMetricRequest(BaseModel):
    category: str
    value: float
    unit: str = ""


class CreateCohortRequest(BaseModel):
    name: str
    cohort_type: str
    criteria: dict[str, Any] = Field(default_factory=dict)
    member_ids: list[str] = Field(default_factory=list)


class AddCohortMemberRequest(BaseModel):
    user_id: str


class CreateInterventionRequest(BaseModel):
    name: str
    protocol_type: str
    user_ids: list[str] = Field(default_factory=list)


class GenerateForecastRequest(BaseModel):
    category: str
    horizon_days: int = Field(30, ge=1, le=365)


_LOCK = RLock()
_metrics: dict[str, list[dict[str, Any]]] = {}
_risk_profiles: dict[str, dict[str, Any]] = {}
_cohorts: dict[str, dict[str, Any]] = {}
_interventions: dict[str, dict[str, Any]] = {}
_forecasts: dict[str, list[dict[str, Any]]] = {}
# A cohort / intervention belongs to whoever created it. Ported from the
# single-user standalone, the researcher surface had no owner concept, so any
# authenticated caller could read another researcher's cohort membership and
# criteria, enumerate every cohort / intervention, and tamper with them by id.
# These side tables confine each object to its creator without changing its wire
# shape. (Note: the summary / effectiveness aggregates still read the metrics of
# whichever user ids the OWNER names — a missing participant-consent / researcher-
# role model that the contract locks in; closing that is an architectural rebuild,
# tracked as a finding, not a request-scoping change.)
_cohort_owners: dict[str, str] = {}
_intervention_owners: dict[str, str] = {}


def _owned_cohort(cohort_id: str, user_id: str) -> dict[str, Any] | None:
    # Caller must hold _LOCK. A cohort owned by another researcher is reported as
    # absent (identical to a missing id) so cohort ids cannot be probed.
    cohort = _cohorts.get(cohort_id)
    if cohort is None or _cohort_owners.get(cohort_id) != user_id:
        return None
    return cohort


def _owned_intervention(intv_id: str, user_id: str) -> dict[str, Any] | None:
    # Caller must hold _LOCK. Same ownership rule as cohorts.
    intervention = _interventions.get(intv_id)
    if intervention is None or _intervention_owners.get(intv_id) != user_id:
        return None
    return intervention


def _parse_category(value: str) -> MetricCategory:
    try:
        return MetricCategory(value)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid category: {value}") from exc


def _parse_cohort_type(value: str) -> CohortType:
    try:
        return CohortType(value)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid cohort type: {value}") from exc


def _parse_intervention_status(value: str) -> InterventionStatus:
    try:
        return InterventionStatus(value)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid status: {value}") from exc


_RISK_RULES: tuple[tuple[str, str, float, bool, float], ...] = (
    # (category, factor_name, threshold, below_threshold, weight)
    ("hrv", "low_hrv", 30.0, True, 30.0),
    ("resting_hr", "elevated_resting_hr", 85.0, False, 25.0),
    ("stress", "high_stress", 70.0, False, 25.0),
    ("sleep_quality", "poor_sleep", 50.0, True, 20.0),
    ("coherence", "low_coherence", 0.3, True, 15.0),
)


def _classify_risk(user_id: str) -> dict[str, Any]:
    with _LOCK:
        user_metrics = list(_metrics.get(user_id, ()))
    by_category: dict[str, list[float]] = {}
    for m in user_metrics:
        by_category.setdefault(m["category"], []).append(float(m["value"]))
    avg: dict[str, float] = {k: sum(v) / len(v) for k, v in by_category.items() if v}
    risk_factors: list[str] = []
    if _HAS_RUST:
        # Build parallel weight/feature vectors for the Rust linear predictor.
        weights: list[float] = []
        features: list[float] = []
        for category, factor, threshold, below, weight in _RISK_RULES:
            if category in avg:
                triggered = avg[category] < threshold if below else avg[category] > threshold
                if triggered:
                    risk_factors.append(factor)
                    weights.append(weight)
                    features.append(1.0)
        # py_predict_linear(features, weights, intercept); no separate intercept.
        score = min(100.0, float(_rust_predict_linear(features, weights, 0.0))) if weights else 0.0
    else:
        score = 0.0
        for category, factor, threshold, below, weight in _RISK_RULES:
            if category in avg:
                triggered = avg[category] < threshold if below else avg[category] > threshold
                if triggered:
                    risk_factors.append(factor)
                    score += weight
        score = min(100.0, score)
    if score < 20:
        level = RiskLevel.LOW
    elif score < 50:
        level = RiskLevel.MODERATE
    elif score < 80:
        level = RiskLevel.HIGH
    else:
        level = RiskLevel.CRITICAL
    return {
        "user_id": user_id,
        "score": round(score, 1),
        "level": level.value,
        "risk_factors": risk_factors,
        "metric_averages": {k: round(v, 2) for k, v in avg.items()},
        "assessed_at": datetime.now(UTC).isoformat(),
    }


def _linear_trend(values: list[float]) -> tuple[float, str]:
    """Return (slope, direction) for the value series.

    Uses ``py_linear_slope`` from the Rust engine when available for
    ~10x throughput on large series; falls back to pure-Python OLS.
    """
    if len(values) < 2:
        return 0.0, "stable"
    n = len(values)
    xs = [float(i) for i in range(n)]
    if _HAS_RUST:
        # py_linear_slope(values) — x is the implicit 0..n-1 index.
        slope = float(_rust_linear_slope(values))
    else:
        mean_x = sum(xs) / n
        mean_y = sum(values) / n
        numerator = sum((xs[i] - mean_x) * (values[i] - mean_y) for i in range(n))
        denominator = sum((x - mean_x) ** 2 for x in xs) or 1.0
        slope = numerator / denominator
    if slope > 0.05:
        direction = "improving"
    elif slope < -0.05:
        direction = "declining"
    else:
        direction = "stable"
    return slope, direction


# -----------------------------------------------------------------------------
# Routes — Status
# -----------------------------------------------------------------------------


@router.get("/status")
def status_route(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    with _LOCK:
        total_metrics = sum(len(v) for v in _metrics.values())
        total_users = len(_metrics)
    return {
        "service": "predictive-health-analytics",
        "phase": 58,
        "available": True,
        "total_users": total_users,
        "total_metrics": total_metrics,
        "total_cohorts": len(_cohorts),
        "total_interventions": len(_interventions),
    }


# -----------------------------------------------------------------------------
# Routes — Metrics
# -----------------------------------------------------------------------------


@router.post("/metrics")
def record_metric(
    request: RecordMetricRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    category = _parse_category(request.category)
    entry = {
        "metric_id": f"hm_{uuid.uuid4().hex[:12]}",
        "user_id": user_id,
        "category": category.value,
        "value": request.value,
        "unit": request.unit,
        "recorded_at": datetime.now(UTC).isoformat(),
    }
    with _LOCK:
        _metrics.setdefault(user_id, []).append(entry)
    return entry


@router.get("/metrics/{path_user_id}")
def get_user_metrics(
    path_user_id: str,
    category: str | None = None,
    limit: int = Query(100, ge=1, le=1000),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    # The path segment is ignored; a caller only ever reads their own metrics.
    del path_user_id
    parsed = _parse_category(category) if category else None
    with _LOCK:
        metrics = list(_metrics.get(user_id, ()))
    if parsed is not None:
        metrics = [m for m in metrics if m["category"] == parsed.value]
    metrics = metrics[-limit:]
    return {"metrics": metrics}


@router.get("/metrics/{path_user_id}/trend/{category}")
def get_metric_trend(
    path_user_id: str,
    category: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    # The path segment is ignored; a caller only ever reads their own trend.
    del path_user_id
    parsed = _parse_category(category)
    with _LOCK:
        metrics = [m for m in _metrics.get(user_id, ()) if m["category"] == parsed.value]
    values = [float(m["value"]) for m in metrics]
    slope, direction = _linear_trend(values)
    return {
        "user_id": user_id,
        "category": parsed.value,
        "sample_count": len(values),
        "mean": round(sum(values) / len(values), 2) if values else 0.0,
        "slope": round(slope, 4),
        "direction": direction,
    }


# -----------------------------------------------------------------------------
# Routes — Risk
# -----------------------------------------------------------------------------


@router.post("/risk/{path_user_id}/assess")
def assess_risk(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    # The path segment is ignored; a caller only ever assesses their own risk.
    del path_user_id
    profile = _classify_risk(user_id)
    with _LOCK:
        _risk_profiles[user_id] = profile
    return profile


@router.get("/risk/distribution")
def risk_distribution(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    with _LOCK:
        profiles = list(_risk_profiles.values())
    distribution: dict[str, int] = {level.value: 0 for level in RiskLevel}
    for profile in profiles:
        distribution[profile["level"]] = distribution.get(profile["level"], 0) + 1
    return {"total": len(profiles), "distribution": distribution}


@router.get("/risk/{path_user_id}")
def get_risk_profile(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    # The path segment is ignored; a caller only ever reads their own profile.
    del path_user_id
    with _LOCK:
        profile = _risk_profiles.get(user_id)
    if profile is None:
        raise HTTPException(404, "No risk profile found")
    return profile


# -----------------------------------------------------------------------------
# Routes — Cohorts
# -----------------------------------------------------------------------------


@router.post("/cohorts")
def create_cohort(
    request: CreateCohortRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    cohort_type = _parse_cohort_type(request.cohort_type)
    cohort_id = f"coh_{uuid.uuid4().hex[:12]}"
    cohort = {
        "cohort_id": cohort_id,
        "name": request.name,
        "cohort_type": cohort_type.value,
        "criteria": dict(request.criteria),
        "member_ids": list(request.member_ids),
        "created_at": datetime.now(UTC).isoformat(),
    }
    with _LOCK:
        _cohorts[cohort_id] = cohort
        _cohort_owners[cohort_id] = user_id
    return cohort


@router.get("/cohorts")
def list_cohorts(
    cohort_type: str | None = None,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    parsed = _parse_cohort_type(cohort_type) if cohort_type else None
    with _LOCK:
        cohorts = [c for cid, c in _cohorts.items() if _cohort_owners.get(cid) == user_id]
    if parsed is not None:
        cohorts = [c for c in cohorts if c["cohort_type"] == parsed.value]
    return {"cohorts": cohorts}


@router.get("/cohorts/{cohort_id}")
def get_cohort(
    cohort_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    with _LOCK:
        cohort = _owned_cohort(cohort_id, user_id)
    if cohort is None:
        raise HTTPException(404, "Cohort not found")
    return cohort


@router.post("/cohorts/{cohort_id}/members")
def add_cohort_member(
    cohort_id: str,
    request: AddCohortMemberRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    with _LOCK:
        cohort = _owned_cohort(cohort_id, user_id)
        if cohort is None:
            raise HTTPException(404, "Cohort not found")
        if request.user_id not in cohort["member_ids"]:
            cohort["member_ids"].append(request.user_id)
    return {"ok": True, "member_count": len(cohort["member_ids"])}


@router.get("/cohorts/{cohort_id}/summary")
def cohort_summary(
    cohort_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    with _LOCK:
        cohort = _owned_cohort(cohort_id, user_id)
    if cohort is None:
        raise HTTPException(404, "Cohort not found")
    members = cohort["member_ids"]
    risk_levels: dict[str, int] = {level.value: 0 for level in RiskLevel}
    for user_id in members:
        with _LOCK:
            profile = _risk_profiles.get(user_id)
        if profile is not None:
            risk_levels[profile["level"]] = risk_levels.get(profile["level"], 0) + 1
    return {
        "cohort_id": cohort_id,
        "name": cohort["name"],
        "member_count": len(members),
        "risk_distribution": risk_levels,
    }


# -----------------------------------------------------------------------------
# Routes — Interventions
# -----------------------------------------------------------------------------


@router.post("/interventions")
def create_intervention(
    request: CreateInterventionRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    intv_id = f"intv_{uuid.uuid4().hex[:12]}"
    intervention = {
        "intervention_id": intv_id,
        "name": request.name,
        "protocol_type": request.protocol_type,
        "user_ids": list(request.user_ids),
        "status": InterventionStatus.ACTIVE.value,
        "created_at": datetime.now(UTC).isoformat(),
        "completed_at": None,
    }
    with _LOCK:
        _interventions[intv_id] = intervention
        _intervention_owners[intv_id] = user_id
    return intervention


@router.get("/interventions")
def list_interventions(
    status: str | None = None,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    parsed = _parse_intervention_status(status) if status else None
    with _LOCK:
        interventions = [
            i for iid, i in _interventions.items() if _intervention_owners.get(iid) == user_id
        ]
    if parsed is not None:
        interventions = [i for i in interventions if i["status"] == parsed.value]
    return {"interventions": interventions}


@router.get("/interventions/{intv_id}")
def get_intervention(
    intv_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    with _LOCK:
        intervention = _owned_intervention(intv_id, user_id)
    if intervention is None:
        raise HTTPException(404, "Intervention not found")
    return intervention


@router.post("/interventions/{intv_id}/complete")
def complete_intervention(
    intv_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    with _LOCK:
        intervention = _owned_intervention(intv_id, user_id)
        if intervention is None or intervention["status"] != InterventionStatus.ACTIVE.value:
            raise HTTPException(400, "Cannot complete intervention")
        intervention["status"] = InterventionStatus.COMPLETED.value
        intervention["completed_at"] = datetime.now(UTC).isoformat()
    return {"ok": True, "intervention_id": intv_id}


@router.get("/interventions/{intv_id}/effectiveness")
def intervention_effectiveness(
    intv_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    with _LOCK:
        intervention = _owned_intervention(intv_id, user_id)
    if intervention is None:
        raise HTTPException(404, "Intervention not found")
    # Effectiveness = average improvement across participating users'
    # focus and coherence metrics (closed-form, deterministic).
    participants = intervention["user_ids"]
    improvements: list[float] = []
    for user_id in participants:
        with _LOCK:
            user_metrics = list(_metrics.get(user_id, ()))
        focus = [float(m["value"]) for m in user_metrics if m["category"] == "focus"]
        if len(focus) >= 2:
            improvements.append(focus[-1] - focus[0])
    mean_improvement = sum(improvements) / len(improvements) if improvements else 0.0
    return {
        "intervention_id": intv_id,
        "name": intervention["name"],
        "participant_count": len(participants),
        "mean_focus_improvement": round(mean_improvement, 2),
        "status": intervention["status"],
    }


# -----------------------------------------------------------------------------
# Routes — Forecasting
# -----------------------------------------------------------------------------


@router.post("/forecasts")
def generate_forecast(
    request: GenerateForecastRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    category = _parse_category(request.category)
    with _LOCK:
        user_metrics = [m for m in _metrics.get(user_id, ()) if m["category"] == category.value]
    values = [float(m["value"]) for m in user_metrics]
    if len(values) < 3:
        raise HTTPException(400, "Insufficient data for forecast")
    slope, direction = _linear_trend(values)
    current = values[-1]
    predicted = current + slope * request.horizon_days
    forecast = {
        "forecast_id": f"fc_{uuid.uuid4().hex[:12]}",
        "user_id": user_id,
        "category": category.value,
        "horizon_days": request.horizon_days,
        "current_value": round(current, 2),
        "predicted_value": round(predicted, 2),
        "slope_per_day": round(slope, 4),
        "direction": direction,
        "confidence": round(min(1.0, 0.3 + len(values) * 0.03), 3),
        "generated_at": datetime.now(UTC).isoformat(),
    }
    with _LOCK:
        _forecasts.setdefault(user_id, []).append(forecast)
    return forecast


@router.get("/forecasts/{path_user_id}")
def get_user_forecasts(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    # The path segment is ignored; a caller only ever reads their own forecasts.
    del path_user_id
    with _LOCK:
        forecasts = list(_forecasts.get(user_id, ()))
    return {"forecasts": forecasts}


# -----------------------------------------------------------------------------
# Routes — Population
# -----------------------------------------------------------------------------


@router.get("/population/summary")
def population_summary(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    with _LOCK:
        total_users = len(_metrics)
        total_metrics = sum(len(v) for v in _metrics.values())
        profiles = list(_risk_profiles.values())
    risk_distribution: dict[str, int] = {level.value: 0 for level in RiskLevel}
    for profile in profiles:
        risk_distribution[profile["level"]] = risk_distribution.get(profile["level"], 0) + 1
    avg_score = sum(p["score"] for p in profiles) / len(profiles) if profiles else 0.0
    return {
        "total_users": total_users,
        "total_metrics": total_metrics,
        "assessed_users": len(profiles),
        "risk_distribution": risk_distribution,
        "mean_risk_score": round(avg_score, 2),
    }
