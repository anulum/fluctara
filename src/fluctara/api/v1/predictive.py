# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Predictive
"""REST endpoints for predictive health — ORM-backed.

Every route runs behind the global ``AuthMiddleware``. The per-user surfaces —
metrics, trends, risk, forecast and interventions — bind the caller from the
bearer token and are scoped to it; the ``/{path_user_id}`` frontend aliases
discard the embedded id and read identity from the JWT (no IDOR). An
intervention is a per-user resource (it carries the owner's private clinical
plan and its lifecycle), so every by-id intervention route resolves through the
owner: a foreign or unknown id folds into the 404 a missing one gives, and the
listing is always scoped to the caller (never a client ``?user_id=``).

Cohorts and the population summary are research constructs over many accounts.
Defining cohorts, listing them, reading a cohort with its member ids and reading
the population summary require the operator role. Membership is the account's own
decision: a caller enrols or withdraws only itself (naming another account is a 403,
for operators too, since no consent from that account is recorded), and the answer
carries the member count and the caller's own membership, never other members' ids.

Metrics are the registered ones (``fluctara.predictive.metrics``): recording, reading,
trends and forecasts refuse any other metric type with 422. Trends and forecasts word each
metric by its direction, and the risk level is a rule over trends whose ``basis`` says so.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, field_validator

from fluctara.api.v1.deps import get_current_user_id, require_operator, require_same_account
from fluctara.db.deps import Session, get_db
from fluctara.predictive.metrics import metric_catalogue, metric_definition
from fluctara.predictive.orm_store import ORMPredictiveHealthStore
from fluctara.refusals import refusal_detail

router = APIRouter(prefix="/api/v1/predictive", tags=["predictive"])


def _engine(db: Session = Depends(get_db)) -> ORMPredictiveHealthStore:
    return ORMPredictiveHealthStore(db=db)


class MetricRequest(BaseModel):
    """One finite value of a registered metric with an optional source label."""

    model_config = ConfigDict(allow_inf_nan=False)
    metric_type: str
    value: StrictFloat | StrictInt
    source: str = Field("", max_length=64)

    @field_validator("metric_type")
    @classmethod
    def _registered_metric(cls, value: str) -> str:
        metric_definition(value)
        return value


class CohortRequest(BaseModel):
    """A cohort definition: a name, a description and selection criteria."""

    name: str = Field(..., min_length=1, max_length=128)
    description: str = Field("", max_length=2000)
    criteria: dict[str, Any] | None = Field(None, max_length=64)


class CohortMemberRequest(BaseModel):
    """The account to enrol; it may only name the caller, and ``None`` means the caller."""

    user_id: str | None = None


class InterventionRequest(BaseModel):
    """A proposed intervention's name and description."""

    name: str
    description: str = ""


class EffectivenessRequest(BaseModel):
    """The effectiveness of a completed intervention on a 0–1 scale."""

    model_config = ConfigDict(allow_inf_nan=False)
    effectiveness: StrictFloat | StrictInt = Field(..., ge=0.0, le=1.0)


def _registered_metric_or_422(metric_type: str) -> str:
    """Return ``metric_type`` when it is registered; answer 422 naming the known types otherwise."""
    try:
        metric_definition(metric_type)
    except ValueError as exc:
        raise HTTPException(422, refusal_detail(exc, "Unknown metric type")) from None
    return metric_type


def _membership_view(cohort: dict[str, Any], caller: str) -> dict[str, Any]:
    """Return what a member may see of ``cohort``: no other account's id."""
    members = cohort.get("member_ids", [])
    return {
        "cohort_id": cohort["cohort_id"],
        "name": cohort["name"],
        "description": cohort["description"],
        "member_count": len(members),
        "is_member": caller in members,
    }


# --- Metrics ---


@router.get("/metrics")
def list_metric_types() -> Any:
    """List the registered metrics with identifier, name, unit and direction."""
    return metric_catalogue()


@router.post("/metrics")
def record_metric(
    req: MetricRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    """Record a metric for the caller; the unit is derived from the metric type."""
    return eng.record_metric(user_id, req.metric_type, float(req.value), req.source)


@router.get("/metrics/{path_user_id}")
def get_metrics_for_user(
    path_user_id: str,
    metric_type: str | None = None,
    limit: int = Query(100, ge=1, le=1000),
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    """Return up to ``limit`` of the caller's readings, newest first; the path id is ignored."""
    # The SvelteKit frontend embeds the authenticated user id in the
    # URL; the handler discards it and reads identity from the JWT so
    # cross-user reads are not possible through this alias.
    del path_user_id
    if metric_type is not None:
        _registered_metric_or_422(metric_type)
    return {"metrics": eng.get_metrics(user_id, metric_type, limit)}


@router.get("/trends/{metric_type}")
def compute_trend(
    metric_type: str,
    window: int = Query(14, ge=2, le=365),
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    """Return the direction-aware trend of the caller's last ``window`` readings of a metric."""
    return eng.compute_trend(user_id, _registered_metric_or_422(metric_type), window)


# --- Risk ---


@router.post("/risk")
def assess_risk(
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    """Apply the trend rule to the caller's metrics and store the level with its ``basis``."""
    return eng.assess_risk(user_id)


@router.get("/risk")
def get_risk(
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    """Return the caller's stored risk profile, or ``null`` before an assessment."""
    return eng.get_risk(user_id)


# --- Cohorts ---


@router.post("/cohorts")
def create_cohort(
    req: CohortRequest,
    _operator: str = Depends(require_operator),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    """Define an empty cohort (operator role)."""
    return eng.create_cohort(req.name, req.description, req.criteria)


@router.get("/cohorts")
def list_cohorts(
    _operator: str = Depends(require_operator),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    """List every cohort with its member ids (operator role)."""
    return {"cohorts": eng.list_cohorts()}


@router.get("/cohorts/{cohort_id}")
def get_cohort(
    cohort_id: str,
    _operator: str = Depends(require_operator),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    """Return one cohort with its member ids (operator role); unknown ids are a 404."""
    c = eng.get_cohort(cohort_id)
    if not c:
        raise HTTPException(404, "Cohort not found")
    return c


@router.post("/cohorts/{cohort_id}/members")
def add_member(
    cohort_id: str,
    req: CohortMemberRequest | None = None,
    caller: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    """Enrol the caller in a cohort; naming another account is a 403, unknown ids a 404."""
    user_id = require_same_account(req.user_id if req else None, caller)
    c = eng.add_to_cohort(cohort_id, user_id)
    if not c:
        raise HTTPException(404, "Cohort not found")
    return _membership_view(c, user_id)


@router.delete("/cohorts/{cohort_id}/members")
def remove_member(
    cohort_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    """Withdraw the caller from a cohort; unknown ids are a 404."""
    c = eng.remove_from_cohort(cohort_id, user_id)
    if not c:
        raise HTTPException(404, "Cohort not found")
    return _membership_view(c, user_id)


# --- Interventions ---


@router.post("/interventions")
def create_intervention(
    req: InterventionRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    """Propose an intervention owned by the caller."""
    return eng.create_intervention(user_id, req.name, req.description)


@router.get("/interventions")
def list_interventions(
    status: str | None = None,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    """List the caller's interventions, optionally in one status."""
    # Always scoped to the caller — a client `?user_id=` cannot enumerate
    # another account's interventions, nor can an omitted filter return all.
    return {"interventions": eng.list_interventions(user_id, status)}


@router.get("/interventions/{intervention_id}")
def get_intervention(
    intervention_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    """Return one of the caller's interventions; foreign and unknown ids are a 404."""
    iv = eng.get_intervention(intervention_id, user_id)
    if not iv:
        raise HTTPException(404, "Intervention not found")
    return iv


@router.post("/interventions/{intervention_id}/start")
def start_intervention(
    intervention_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    """Mark one of the caller's interventions active; foreign and unknown ids are a 404."""
    iv = eng.start_intervention(intervention_id, user_id)
    if not iv:
        raise HTTPException(404, "Intervention not found")
    return iv


@router.post("/interventions/{intervention_id}/complete")
def complete_intervention(
    intervention_id: str,
    req: EffectivenessRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    """Complete one of the caller's interventions with its 0–1 effectiveness."""
    iv = eng.complete_intervention(intervention_id, float(req.effectiveness), user_id)
    if not iv:
        raise HTTPException(404, "Intervention not found")
    return iv


@router.post("/interventions/{intervention_id}/cancel")
def cancel_intervention(
    intervention_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    """Cancel one of the caller's interventions; foreign and unknown ids are a 404."""
    iv = eng.cancel_intervention(intervention_id, user_id)
    if not iv:
        raise HTTPException(404, "Intervention not found")
    return iv


# --- Forecasting ---


@router.get("/forecast/{metric_type}")
def forecast(
    metric_type: str,
    horizon_days: int = Query(7, ge=1, le=90),
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    """Extrapolate the caller's last 30 readings of a metric against time over ``horizon_days``."""
    return eng.forecast(user_id, _registered_metric_or_422(metric_type), horizon_days)


@router.get("/forecast/{path_user_id}/{metric_type}")
def forecast_for_user(
    path_user_id: str,
    metric_type: str,
    horizon_days: int = Query(7, ge=1, le=90),
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    """Return the caller's forecast for a metric; the path id is ignored."""
    # Frontend URL carries the caller's user id; handler discards it
    # and reads identity from the JWT to prevent IDOR.
    del path_user_id
    return eng.forecast(user_id, _registered_metric_or_422(metric_type), horizon_days)


@router.get("/trends/{path_user_id}/{metric_type}")
def trend_for_user(
    path_user_id: str,
    metric_type: str,
    window: int = Query(14, ge=2, le=365),
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    """Return the caller's trend for a metric; the path id is ignored."""
    del path_user_id
    return eng.compute_trend(user_id, _registered_metric_or_422(metric_type), window)


@router.get("/risk/{path_user_id}")
def risk_for_user(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    """Return the caller's stored risk profile; the path id is ignored."""
    del path_user_id
    return eng.get_risk(user_id)


# --- Population ---


@router.get("/population")
def population_summary(
    _operator: str = Depends(require_operator),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    """Return account count, risk distribution, metric means and active interventions.

    Aggregates over every account, so it requires the operator role.
    """
    return eng.population_summary()
