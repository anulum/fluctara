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

Trends, forecasts and their wording come from the shared rules in
:mod:`fluctara.predictive.trends`, over the category directions in
:mod:`fluctara.analytics.metric_categories`: a rise in a metric where lower is
better (stress, resting heart rate) reads as declining, never as improving, and a
forecast extrapolates recorded time in days rather than the position of a reading
in the list. The risk level is a fixed-weight rule published with its method and
basis; it is not a clinical assessment.

Platform-wide aggregates (``/status`` counts, ``/risk/distribution``,
``/population/summary``) are operator-only, as on the predictive surface.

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
  ledger.
"""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime
from enum import StrEnum
from threading import RLock
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from fluctara.analytics.metric_categories import (
    RISK_BASIS,
    RISK_METHOD,
    category_definition,
)
from fluctara.analytics.orm_compat_store import ORMHealthAnalyticsCompatStore
from fluctara.api.v1.deps import get_current_user_id, require_operator
from fluctara.db.deps import Session, get_db
from fluctara.predictive.trends import (
    MIN_FORECAST_READINGS,
    forecast_summary,
    trend_summary,
)

if TYPE_CHECKING:
    from fluctara_engine import py_predict_linear as _rust_predict_linear
else:
    try:
        from fluctara_engine import py_predict_linear as _rust_predict_linear
    except ImportError:
        _rust_predict_linear = None

_HAS_RUST = _rust_predict_linear is not None

router = APIRouter(prefix="/api/v3/health-analytics", tags=["health-analytics"])


def _engine(db: Session = Depends(get_db)) -> ORMHealthAnalyticsCompatStore:
    return ORMHealthAnalyticsCompatStore(db=db)


class MetricCategory(StrEnum):
    """Categories a metric may be recorded under; each has a direction in CATEGORIES."""

    HRV = "hrv"
    RESTING_HR = "resting_hr"
    SLEEP_QUALITY = "sleep_quality"
    STRESS = "stress"
    FOCUS = "focus"
    COHERENCE = "coherence"
    BLOOD_PRESSURE = "blood_pressure"
    OXYGEN_SATURATION = "oxygen_saturation"


def _reject_bool_float(value: Any) -> Any:
    """Refuse JSON booleans before float parsing."""
    if isinstance(value, bool):
        raise ValueError("Boolean value is not a valid number")
    return value


def _reject_bool_int(value: Any) -> Any:
    """Refuse JSON booleans before integer parsing."""
    if isinstance(value, bool):
        raise ValueError("Boolean value is not a valid integer")
    return value


_NonBoolFloat = Annotated[float, BeforeValidator(_reject_bool_float)]
_NonBoolInt = Annotated[int, BeforeValidator(_reject_bool_int)]


class CohortType(StrEnum):
    """Supported cohort classifications."""

    RESEARCH = "research"
    CLINICAL = "clinical"
    WELLNESS = "wellness"
    DEMOGRAPHIC = "demographic"


class InterventionStatus(StrEnum):
    """Lifecycle states for a tracked intervention."""

    ACTIVE = "active"
    COMPLETED = "completed"
    PAUSED = "paused"
    CANCELLED = "cancelled"


class RiskLevel(StrEnum):
    """Rule-based risk level buckets."""

    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    CRITICAL = "critical"


class RecordMetricRequest(BaseModel):
    """Request payload for recording a finite health metric reading."""

    model_config = ConfigDict(allow_inf_nan=False)
    category: str
    value: _NonBoolFloat
    unit: str = ""


class CreateCohortRequest(BaseModel):
    """Request payload for creating an owner-scoped cohort."""

    name: str
    cohort_type: str
    criteria: dict[str, Any] = Field(default_factory=dict)
    member_ids: list[str] = Field(default_factory=list)


class AddCohortMemberRequest(BaseModel):
    """Request payload for adding one member identifier to a cohort."""

    user_id: str


class CreateInterventionRequest(BaseModel):
    """Request payload for creating an owner-scoped protocol intervention."""

    name: str
    protocol_type: str
    user_ids: list[str] = Field(default_factory=list)


class GenerateForecastRequest(BaseModel):
    """Request payload for generating a time-based metric forecast."""

    category: str
    horizon_days: _NonBoolInt = Field(30, ge=1, le=365)


# Metric / risk / cohort / intervention / forecast state now lives in the sealed
# GenericStore via ORMHealthAnalyticsCompatStore; the original owner side tables
# (_cohort_owners / _intervention_owners) are folded into the GenericStore.user_id
# column. This process-level lock preserves the original module's read-modify-write
# semantics across the per-request stores (metric/forecast appends, cohort
# membership, intervention completion) — the per-request DB sessions do not
# serialise those on their own. (The summary / effectiveness aggregates still read
# whichever user ids the OWNER names by id — the contract-locked residual, carried
# over unchanged; closing it is an architectural rebuild tracked as a finding.)
_LOCK = RLock()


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


def _classify_risk(store: ORMHealthAnalyticsCompatStore, user_id: str) -> dict[str, Any]:
    # Caller holds _LOCK. Reads the user's metrics through the store, then scores
    # rule-based (Rust predictor when available, pure-Python otherwise).
    user_metrics = store.list_metrics(user_id)
    by_category: dict[str, list[float]] = {}
    for m in user_metrics:
        by_category.setdefault(m["category"], []).append(float(m["value"]))
    avg: dict[str, float] = {
        k: math.fsum(x / len(v) for x in v) for k, v in by_category.items() if v
    }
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
        "method": RISK_METHOD,
        "basis": RISK_BASIS,
        "assessed_at": datetime.now(UTC).isoformat(),
    }


# -----------------------------------------------------------------------------
# Routes — Status
# -----------------------------------------------------------------------------


@router.get("/status")
def status_route(
    _operator: str = Depends(require_operator),
    store: ORMHealthAnalyticsCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """Report the service and platform-wide counts; operators only."""
    with _LOCK:
        total_users = store.users_with_metrics()
        total_metrics = store.total_metric_count()
        total_cohorts = store.count_cohorts()
        total_interventions = store.count_interventions()
    return {
        "service": "predictive-health-analytics",
        "phase": 58,
        "available": True,
        "total_users": total_users,
        "total_metrics": total_metrics,
        "total_cohorts": total_cohorts,
        "total_interventions": total_interventions,
    }


# -----------------------------------------------------------------------------
# Routes — Metrics
# -----------------------------------------------------------------------------


@router.post("/metrics")
def record_metric(
    request: RecordMetricRequest,
    user_id: str = Depends(get_current_user_id),
    store: ORMHealthAnalyticsCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """Record one finite health metric reading for the authenticated caller."""
    category = _parse_category(request.category)
    metric_id = f"hm_{uuid.uuid4().hex[:12]}"
    entry = {
        "metric_id": metric_id,
        "user_id": user_id,
        "category": category.value,
        "value": request.value,
        "unit": request.unit,
        "recorded_at": datetime.now(UTC).isoformat(),
    }
    with _LOCK:
        store.append_metric(user_id, entry)
        store.record_audit("health.metric.record", user_id, "health_metric", metric_id)
    return entry


@router.get("/metrics/{path_user_id}")
def get_user_metrics(
    path_user_id: str,
    category: str | None = None,
    limit: int = Query(100, ge=1, le=1000),
    user_id: str = Depends(get_current_user_id),
    store: ORMHealthAnalyticsCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """Return the caller's newest metrics, optionally filtered by category."""
    # The path segment is ignored; a caller only ever reads their own metrics.
    del path_user_id
    parsed = _parse_category(category) if category else None
    with _LOCK:
        metrics = store.list_metrics(user_id)
    if parsed is not None:
        metrics = [m for m in metrics if m["category"] == parsed.value]
    metrics = metrics[-limit:]
    return {"metrics": metrics}


@router.get("/metrics/{path_user_id}/trend/{category}")
def get_metric_trend(
    path_user_id: str,
    category: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMHealthAnalyticsCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """Compute direction-aware trend summary and overflow-safe mean for one metric category."""
    # The path segment is ignored; a caller only ever reads their own trend.
    del path_user_id
    parsed = _parse_category(category)
    with _LOCK:
        metrics = [m for m in store.list_metrics(user_id) if m["category"] == parsed.value]
    values = [float(m["value"]) for m in metrics]
    summary = trend_summary(category_definition(parsed.value), values)
    mean_val = round(math.fsum(x / len(values) for x in values), 2) if values else 0.0
    return {
        "user_id": user_id,
        "category": parsed.value,
        "sample_count": len(values),
        "mean": mean_val,
        "slope": summary["slope"],
        "change_pct": summary["change_pct"],
        "metric_direction": summary["direction"],
        "direction": summary["trend"],
    }


# -----------------------------------------------------------------------------
# Routes — Risk
# -----------------------------------------------------------------------------


@router.post("/risk/{path_user_id}/assess")
def assess_risk(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMHealthAnalyticsCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """Evaluate and persist the caller's rule-based risk profile from recorded metrics."""
    # The path segment is ignored; a caller only ever assesses their own risk.
    del path_user_id
    with _LOCK:
        profile = _classify_risk(store, user_id)
        store.save_risk(user_id, profile)
        store.record_audit("health.risk.assess", user_id, "health_risk", user_id)
    return profile


@router.get("/risk/distribution")
def risk_distribution(
    _operator: str = Depends(require_operator),
    store: ORMHealthAnalyticsCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """Report how many accounts sit at each risk level; operators only."""
    with _LOCK:
        profiles = store.all_risk_profiles()
    distribution: dict[str, int] = {level.value: 0 for level in RiskLevel}
    for profile in profiles:
        distribution[profile["level"]] = distribution.get(profile["level"], 0) + 1
    return {"total": len(profiles), "distribution": distribution}


@router.get("/risk/{path_user_id}")
def get_risk_profile(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMHealthAnalyticsCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """Return the caller's stored risk profile, or 404 if none has been assessed."""
    # The path segment is ignored; a caller only ever reads their own profile.
    del path_user_id
    with _LOCK:
        profile = store.get_risk(user_id)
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
    store: ORMHealthAnalyticsCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """Create an owner-scoped cohort with deduplicated member identifiers."""
    cohort_type = _parse_cohort_type(request.cohort_type)
    cohort_id = f"coh_{uuid.uuid4().hex[:12]}"
    cohort = {
        "cohort_id": cohort_id,
        "name": request.name,
        "cohort_type": cohort_type.value,
        "criteria": dict(request.criteria),
        "member_ids": list(dict.fromkeys(request.member_ids)),
        "created_at": datetime.now(UTC).isoformat(),
    }
    with _LOCK:
        store.save_cohort(cohort, user_id)
        store.record_audit("health.cohort.create", user_id, "health_cohort", cohort_id)
    return cohort


@router.get("/cohorts")
def list_cohorts(
    cohort_type: str | None = None,
    user_id: str = Depends(get_current_user_id),
    store: ORMHealthAnalyticsCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """List cohorts owned by the authenticated caller, optionally filtered by type."""
    parsed = _parse_cohort_type(cohort_type) if cohort_type else None
    with _LOCK:
        cohorts = store.list_cohorts(user_id)
    if parsed is not None:
        cohorts = [c for c in cohorts if c["cohort_type"] == parsed.value]
    return {"cohorts": cohorts}


@router.get("/cohorts/{cohort_id}")
def get_cohort(
    cohort_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMHealthAnalyticsCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """Return one cohort owned by the caller, or 404 if absent or unowned."""
    with _LOCK:
        cohort = store.get_owned_cohort(cohort_id, user_id)
    if cohort is None:
        raise HTTPException(404, "Cohort not found")
    return cohort


@router.post("/cohorts/{cohort_id}/members")
def add_cohort_member(
    cohort_id: str,
    request: AddCohortMemberRequest,
    user_id: str = Depends(get_current_user_id),
    store: ORMHealthAnalyticsCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """Idempotently add a member identifier to an owned cohort."""
    with _LOCK:
        cohort = store.get_owned_cohort(cohort_id, user_id)
        if cohort is None:
            raise HTTPException(404, "Cohort not found")
        if request.user_id not in cohort["member_ids"]:
            cohort["member_ids"].append(request.user_id)
            store.save_cohort(cohort, user_id)
            store.record_audit("health.cohort.member.add", user_id, "health_cohort", cohort_id)
    return {"ok": True, "member_count": len(cohort["member_ids"])}


@router.get("/cohorts/{cohort_id}/summary")
def cohort_summary(
    cohort_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMHealthAnalyticsCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """Return member count and risk-level distribution for an owned cohort."""
    with _LOCK:
        cohort = store.get_owned_cohort(cohort_id, user_id)
    if cohort is None:
        raise HTTPException(404, "Cohort not found")
    members = cohort["member_ids"]
    risk_levels: dict[str, int] = {level.value: 0 for level in RiskLevel}
    # Documented residual: the owner aggregates over the user ids they named, so
    # a member's risk is read by id (not owner-scoped) — carried over verbatim.
    for member_id in members:
        with _LOCK:
            profile = store.get_risk(member_id)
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
    store: ORMHealthAnalyticsCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """Create an owner-scoped active intervention with deduplicated participant ids."""
    intv_id = f"intv_{uuid.uuid4().hex[:12]}"
    intervention = {
        "intervention_id": intv_id,
        "name": request.name,
        "protocol_type": request.protocol_type,
        "user_ids": list(dict.fromkeys(request.user_ids)),
        "status": InterventionStatus.ACTIVE.value,
        "created_at": datetime.now(UTC).isoformat(),
        "completed_at": None,
    }
    with _LOCK:
        store.save_intervention(intervention, user_id)
        store.record_audit("health.intervention.create", user_id, "health_intervention", intv_id)
    return intervention


@router.get("/interventions")
def list_interventions(
    status: str | None = None,
    user_id: str = Depends(get_current_user_id),
    store: ORMHealthAnalyticsCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """List interventions owned by the caller, optionally filtered by status."""
    parsed = _parse_intervention_status(status) if status else None
    with _LOCK:
        interventions = store.list_interventions(user_id)
    if parsed is not None:
        interventions = [i for i in interventions if i["status"] == parsed.value]
    return {"interventions": interventions}


@router.get("/interventions/{intv_id}")
def get_intervention(
    intv_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMHealthAnalyticsCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """Return one intervention owned by the caller, or 404 if absent or unowned."""
    with _LOCK:
        intervention = store.get_owned_intervention(intv_id, user_id)
    if intervention is None:
        raise HTTPException(404, "Intervention not found")
    return intervention


@router.post("/interventions/{intv_id}/complete")
def complete_intervention(
    intv_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMHealthAnalyticsCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """Mark an active caller-owned intervention as completed."""
    with _LOCK:
        intervention = store.get_owned_intervention(intv_id, user_id)
        if intervention is None or intervention["status"] != InterventionStatus.ACTIVE.value:
            raise HTTPException(400, "Cannot complete intervention")
        intervention["status"] = InterventionStatus.COMPLETED.value
        intervention["completed_at"] = datetime.now(UTC).isoformat()
        store.save_intervention(intervention, user_id)
        store.record_audit("health.intervention.complete", user_id, "health_intervention", intv_id)
    return {"ok": True, "intervention_id": intv_id}


@router.get("/interventions/{intv_id}/effectiveness")
def intervention_effectiveness(
    intv_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMHealthAnalyticsCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """Compute overflow-safe mean focus improvement across an owned intervention's participants."""
    with _LOCK:
        intervention = store.get_owned_intervention(intv_id, user_id)
    if intervention is None:
        raise HTTPException(404, "Intervention not found")
    # Effectiveness = average improvement across participating users'
    # focus and coherence metrics (closed-form, deterministic). Documented
    # residual: the owner names the participants, so their metrics are read by id.
    participants = intervention["user_ids"]
    improvements: list[float] = []
    for participant_id in participants:
        with _LOCK:
            user_metrics = store.list_metrics(participant_id)
        focus = [float(m["value"]) for m in user_metrics if m["category"] == "focus"]
        if len(focus) >= 2:
            improvements.append(focus[-1] - focus[0])
    mean_improvement = (
        math.fsum(x / len(improvements) for x in improvements) if improvements else 0.0
    )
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
    store: ORMHealthAnalyticsCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """Generate and persist a day-extrapolated forecast for the caller's metric series."""
    category = _parse_category(request.category)
    with _LOCK:
        user_metrics = [m for m in store.list_metrics(user_id) if m["category"] == category.value]
    if len(user_metrics) < MIN_FORECAST_READINGS:
        raise HTTPException(400, "Insufficient data for forecast")
    definition = category_definition(category.value)
    summary = forecast_summary(definition, user_metrics, request.horizon_days)
    if not summary["predicted_values"]:
        raise HTTPException(
            400,
            f"Insufficient data for forecast: {summary['samples_used']} readings over "
            f"{summary['span_days']:g} days",
        )
    forecast_id = f"fc_{uuid.uuid4().hex[:12]}"
    forecast = {
        "forecast_id": forecast_id,
        "user_id": user_id,
        "category": category.value,
        "horizon_days": request.horizon_days,
        "current_value": round(float(user_metrics[-1]["value"]), 2),
        "predicted_value": summary["predicted_values"][-1],
        "predicted_values": summary["predicted_values"],
        "slope_per_day": summary["slope_per_day"],
        "direction": summary["trend"],
        "metric_direction": summary["direction"],
        "method": summary["method"],
        "samples_used": summary["samples_used"],
        "span_days": summary["span_days"],
        "forecast_from": summary["forecast_from"],
        "generated_at": datetime.now(UTC).isoformat(),
    }
    with _LOCK:
        store.append_forecast(user_id, forecast)
        store.record_audit("health.forecast.generate", user_id, "health_forecast", forecast_id)
    return forecast


@router.get("/forecasts/{path_user_id}")
def get_user_forecasts(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMHealthAnalyticsCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """Return previously generated forecasts for the authenticated caller."""
    # The path segment is ignored; a caller only ever reads their own forecasts.
    del path_user_id
    with _LOCK:
        forecasts = store.list_forecasts(user_id)
    return {"forecasts": forecasts}


# -----------------------------------------------------------------------------
# Routes — Population
# -----------------------------------------------------------------------------


@router.get("/population/summary")
def population_summary(
    _operator: str = Depends(require_operator),
    store: ORMHealthAnalyticsCompatStore = Depends(_engine),
) -> dict[str, Any]:
    """Report platform-wide metric and risk totals; operators only."""
    with _LOCK:
        total_users = store.users_with_metrics()
        total_metrics = store.total_metric_count()
        profiles = store.all_risk_profiles()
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
