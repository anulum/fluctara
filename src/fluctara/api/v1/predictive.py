# Fluctara Engine
# Copyright (c) 2023-2026 Miroslav Sotek. All rights reserved.
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for predictive health."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fluctara.predictive.engine import PredictiveEngine

router = APIRouter(prefix="/api/v1/predictive", tags=["predictive"])

_engine: PredictiveEngine | None = None


def _lazy() -> PredictiveEngine:
    global _engine
    if _engine is None:
        _engine = PredictiveEngine()
    return _engine


class MetricRequest(BaseModel):
    user_id: str
    metric_type: str
    value: float
    source: str = ""


class CohortRequest(BaseModel):
    name: str
    description: str = ""
    criteria: dict | None = None


class CohortMemberRequest(BaseModel):
    user_id: str


class InterventionRequest(BaseModel):
    user_id: str
    name: str
    description: str = ""


class EffectivenessRequest(BaseModel):
    effectiveness: float = Field(..., ge=0.0, le=1.0)


# --- Metrics ---


@router.post("/metrics")
def record_metric(req: MetricRequest):
    m = _lazy().record_metric(req.user_id, req.metric_type, req.value, req.source)
    return asdict(m)


@router.get("/metrics/{user_id}")
def get_metrics(user_id: str, metric_type: str | None = None, limit: int = 100):
    return {"metrics": _lazy().get_metrics(user_id, metric_type, limit)}


@router.get("/trends/{user_id}/{metric_type}")
def compute_trend(user_id: str, metric_type: str, window: int = 14):
    return _lazy().compute_trend(user_id, metric_type, window)


# --- Risk ---


@router.post("/risk/{user_id}")
def assess_risk(user_id: str):
    p = _lazy().assess_risk(user_id)
    return asdict(p)


@router.get("/risk/{user_id}")
def get_risk(user_id: str):
    p = _lazy().get_risk(user_id)
    if not p:
        raise HTTPException(404, "No risk profile for user")
    return p


# --- Cohorts ---


@router.post("/cohorts")
def create_cohort(req: CohortRequest):
    c = _lazy().create_cohort(req.name, req.description, req.criteria)
    return asdict(c)


@router.get("/cohorts")
def list_cohorts():
    return {"cohorts": _lazy().list_cohorts()}


@router.get("/cohorts/{cohort_id}")
def get_cohort(cohort_id: str):
    c = _lazy().get_cohort(cohort_id)
    if not c:
        raise HTTPException(404, "Cohort not found")
    return c


@router.post("/cohorts/{cohort_id}/members")
def add_member(cohort_id: str, req: CohortMemberRequest):
    c = _lazy().add_to_cohort(cohort_id, req.user_id)
    if not c:
        raise HTTPException(404, "Cohort not found")
    return c


@router.delete("/cohorts/{cohort_id}/members/{user_id}")
def remove_member(cohort_id: str, user_id: str):
    c = _lazy().remove_from_cohort(cohort_id, user_id)
    if not c:
        raise HTTPException(404, "Cohort not found")
    return c


# --- Interventions ---


@router.post("/interventions")
def create_intervention(req: InterventionRequest):
    iv = _lazy().create_intervention(req.user_id, req.name, req.description)
    return asdict(iv)


@router.get("/interventions")
def list_interventions(user_id: str | None = None, status: str | None = None):
    return {"interventions": _lazy().list_interventions(user_id, status)}


@router.get("/interventions/{intervention_id}")
def get_intervention(intervention_id: str):
    iv = _lazy().get_intervention(intervention_id)
    if not iv:
        raise HTTPException(404, "Intervention not found")
    return iv


@router.post("/interventions/{intervention_id}/start")
def start_intervention(intervention_id: str):
    iv = _lazy().start_intervention(intervention_id)
    if not iv:
        raise HTTPException(404, "Intervention not found")
    return iv


@router.post("/interventions/{intervention_id}/complete")
def complete_intervention(intervention_id: str, req: EffectivenessRequest):
    iv = _lazy().complete_intervention(intervention_id, req.effectiveness)
    if not iv:
        raise HTTPException(404, "Intervention not found")
    return iv


@router.post("/interventions/{intervention_id}/cancel")
def cancel_intervention(intervention_id: str):
    iv = _lazy().cancel_intervention(intervention_id)
    if not iv:
        raise HTTPException(404, "Intervention not found")
    return iv


# --- Forecasting ---


@router.get("/forecast/{user_id}/{metric_type}")
def forecast(user_id: str, metric_type: str, horizon_days: int = 7):
    fc = _lazy().forecast(user_id, metric_type, horizon_days)
    return asdict(fc)


# --- Population ---


@router.get("/population")
def population_summary():
    return _lazy().population_summary()
