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

**Known gap (cohorts + population) — confirmed, not yet closed.** Cohorts are a
research/population construct with no owner: any authenticated caller can create
a cohort, read any cohort's membership by id, and enrol an arbitrary ``user_id``
into it, and the population summary is ungated. Gating these needs a
researcher/operator role — an architectural change tracked with the
operator-surface BFLA work — and is not band-aided here.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db
from fluctara.predictive.orm_store import ORMPredictiveHealthStore

router = APIRouter(prefix="/api/v1/predictive", tags=["predictive"])


def _engine(db: Session = Depends(get_db)) -> ORMPredictiveHealthStore:
    return ORMPredictiveHealthStore(db=db)


class MetricRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    metric_type: str
    value: float
    source: str = ""


class CohortRequest(BaseModel):
    name: str
    description: str = ""
    criteria: dict[str, Any] | None = None


class CohortMemberRequest(BaseModel):
    user_id: str


class InterventionRequest(BaseModel):
    name: str
    description: str = ""


class EffectivenessRequest(BaseModel):
    effectiveness: float = Field(..., ge=0.0, le=1.0)


# --- Metrics ---


@router.get("/metrics")
def list_metric_types(eng: ORMPredictiveHealthStore = Depends(_engine)) -> Any:
    """List available metric types."""
    return [
        {"id": "evs", "name": "EVS Score", "unit": "score"},
        {"id": "hrv_rmssd", "name": "HRV RMSSD", "unit": "ms"},
        {"id": "hrv_coherence", "name": "HRV Coherence", "unit": "ratio"},
        {"id": "sleep_score", "name": "Sleep Score", "unit": "score"},
        {"id": "session_duration", "name": "Session Duration", "unit": "seconds"},
        {"id": "adaptation_count", "name": "Adaptations", "unit": "count"},
    ]


@router.post("/metrics")
def record_metric(
    req: MetricRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    return eng.record_metric(user_id, req.metric_type, req.value, req.source)


@router.get("/metrics/{path_user_id}")
def get_metrics_for_user(
    path_user_id: str,
    metric_type: str | None = None,
    limit: int = 100,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    # The SvelteKit frontend embeds the authenticated user id in the
    # URL; the handler discards it and reads identity from the JWT so
    # cross-user reads are not possible through this alias.
    del path_user_id
    return {"metrics": eng.get_metrics(user_id, metric_type, limit)}


@router.get("/trends/{metric_type}")
def compute_trend(
    metric_type: str,
    window: int = 14,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    return eng.compute_trend(user_id, metric_type, window)


# --- Risk ---


@router.post("/risk")
def assess_risk(
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    return eng.assess_risk(user_id)


@router.get("/risk")
def get_risk(
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    return eng.get_risk(user_id)


# --- Cohorts ---


@router.post("/cohorts")
def create_cohort(
    req: CohortRequest,
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    return eng.create_cohort(req.name, req.description, req.criteria)


@router.get("/cohorts")
def list_cohorts(eng: ORMPredictiveHealthStore = Depends(_engine)) -> Any:
    return {"cohorts": eng.list_cohorts()}


@router.get("/cohorts/{cohort_id}")
def get_cohort(
    cohort_id: str,
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    c = eng.get_cohort(cohort_id)
    if not c:
        raise HTTPException(404, "Cohort not found")
    return c


@router.post("/cohorts/{cohort_id}/members")
def add_member(
    cohort_id: str,
    req: CohortMemberRequest,
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    c = eng.add_to_cohort(cohort_id, req.user_id)
    if not c:
        raise HTTPException(404, "Cohort not found")
    return c


@router.delete("/cohorts/{cohort_id}/members")
def remove_member(
    cohort_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    c = eng.remove_from_cohort(cohort_id, user_id)
    if not c:
        raise HTTPException(404, "Cohort not found")
    return c


# --- Interventions ---


@router.post("/interventions")
def create_intervention(
    req: InterventionRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    return eng.create_intervention(user_id, req.name, req.description)


@router.get("/interventions")
def list_interventions(
    status: str | None = None,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    # Always scoped to the caller — a client `?user_id=` cannot enumerate
    # another account's interventions, nor can an omitted filter return all.
    return {"interventions": eng.list_interventions(user_id, status)}


@router.get("/interventions/{intervention_id}")
def get_intervention(
    intervention_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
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
    iv = eng.complete_intervention(intervention_id, req.effectiveness, user_id)
    if not iv:
        raise HTTPException(404, "Intervention not found")
    return iv


@router.post("/interventions/{intervention_id}/cancel")
def cancel_intervention(
    intervention_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    iv = eng.cancel_intervention(intervention_id, user_id)
    if not iv:
        raise HTTPException(404, "Intervention not found")
    return iv


# --- Forecasting ---


@router.get("/forecast/{metric_type}")
def forecast(
    metric_type: str,
    horizon_days: int = 7,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    return eng.forecast(user_id, metric_type, horizon_days)


@router.get("/forecast/{path_user_id}/{metric_type}")
def forecast_for_user(
    path_user_id: str,
    metric_type: str,
    horizon_days: int = 7,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    # Frontend URL carries the caller's user id; handler discards it
    # and reads identity from the JWT to prevent IDOR.
    del path_user_id
    return eng.forecast(user_id, metric_type, horizon_days)


@router.get("/trends/{path_user_id}/{metric_type}")
def trend_for_user(
    path_user_id: str,
    metric_type: str,
    window: int = 14,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    del path_user_id
    return eng.compute_trend(user_id, metric_type, window)


@router.get("/risk/{path_user_id}")
def risk_for_user(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPredictiveHealthStore = Depends(_engine),
) -> Any:
    del path_user_id
    return eng.get_risk(user_id)


# --- Population ---


@router.get("/population")
def population_summary(eng: ORMPredictiveHealthStore = Depends(_engine)) -> Any:
    return eng.population_summary()
