# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wellnessai
"""REST endpoints for predictive wellness AI: data, predictions, risk, recommendations."""

from __future__ import annotations

import contextlib
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db
from fluctara.wellnessai.engine import (
    PredictionType,
    RecommendationType,
    RiskLevel,
    WellnessAIEngine,
)
from fluctara.wellnessai.orm_engine import ORMWellnessAIEngine

router = APIRouter(prefix="/api/v1/wellnessai", tags=["wellnessai"])


_inmem: WellnessAIEngine | None = None


def _get_inmem() -> WellnessAIEngine:
    global _inmem
    if _inmem is None:
        _inmem = WellnessAIEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMWellnessAIEngine:
    return ORMWellnessAIEngine(db=db)

    return _engine


class RecordDataRequest(BaseModel):
    user_id: str = "default"
    metric: str
    value: float
    source: str = "manual"


class BatchDataPoint(BaseModel):
    metric: str
    value: float
    source: str = "manual"
    timestamp: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class BatchRequest(BaseModel):
    user_id: str = "default"
    data_points: list[BatchDataPoint]


class PredictRequest(BaseModel):
    user_id: str = "default"
    types: list[str] = Field(default_factory=lambda: ["mood", "stress", "sleep"])
    features: dict[str, float] = Field(default_factory=dict)


class TrajectoryRequest(BaseModel):
    user_id: str = "default"
    types: list[str] = Field(default_factory=lambda: ["mood", "stress"])
    features: dict[str, float] = Field(default_factory=dict)
    days_ahead: int = Field(7, ge=1, le=30)


class RiskRequest(BaseModel):
    user_id: str = "default"
    risk_type: str = "burnout"
    indicators: dict[str, float] = Field(default_factory=dict)


class RecommendRequest(BaseModel):
    user_id: str = "default"
    goals: list[str] = Field(default_factory=lambda: ["stress", "sleep"])
    available_time: int | None = None
    features: dict[str, float] = Field(default_factory=dict)


class TrendsRequest(BaseModel):
    user_id: str = "default"
    metrics: list[str] = Field(default_factory=lambda: ["mood", "stress"])
    window_days: int = Field(14, ge=1, le=90)


class InsightsRequest(BaseModel):
    user_id: str = "default"
    features: dict[str, float] = Field(default_factory=dict)


@router.post("/data/record")
def record_data(req: RecordDataRequest) -> Any:
    return _get_inmem().record_data(req.user_id, req.metric, req.value, req.source)


@router.post("/data/batch")
def record_batch(req: BatchRequest) -> Any:
    points = [p.model_dump() for p in req.data_points]
    return _get_inmem().record_batch(req.user_id, points)


@router.get("/data/history")
def get_history(
    user_id: str = Depends(get_current_user_id), metric: str | None = None, limit: int = 100
) -> Any:
    return {"history": _get_inmem().get_history(user_id, metric, limit)}


@router.post("/predict")
def get_predictions(req: PredictRequest) -> Any:
    return {"predictions": _get_inmem().get_predictions(req.user_id, req.types, req.features)}


@router.post("/predict/trajectory")
def get_trajectory(req: TrajectoryRequest) -> Any:
    return {
        "trajectory": _get_inmem().get_trajectory(
            req.user_id, req.types, req.features, req.days_ahead
        )
    }


@router.get("/predict/types")
def prediction_types() -> Any:
    return {"types": [t.value for t in PredictionType]}


@router.post("/risk/assess")
def assess_risk(req: RiskRequest) -> Any:
    try:
        return _get_inmem().get_risk(req.user_id, req.risk_type, req.indicators)
    except KeyError as exc:
        raise HTTPException(400, str(exc)) from None


@router.get("/risk/types")
def risk_types() -> Any:
    return {"types": list(_RISK_CONFIGS := {"burnout", "relapse", "crisis"})}


@router.post("/risk/monitor")
def monitor_risk(req: RiskRequest) -> Any:
    """Assess all known risk types for a user."""
    engine = _get_inmem()
    results = []
    for rtype in ("burnout", "relapse", "crisis"):
        with contextlib.suppress(KeyError):
            results.append(engine.get_risk(req.user_id, rtype, req.indicators))
    return {"assessments": results}


@router.post("/recommendations")
def get_recommendations(req: RecommendRequest) -> Any:
    return {
        "recommendations": _get_inmem().get_recommendations(
            req.user_id, req.goals, req.available_time, req.features
        )
    }


@router.get("/recommendations/goals")
def available_goals() -> Any:
    return {
        "goals": ["mood", "stress", "sleep", "energy", "focus", "anxiety", "burnout", "relapse"]
    }


@router.get("/recommendations/interventions")
def list_interventions() -> Any:
    from fluctara.wellnessai.engine import _INTERVENTION_LIBRARY

    return {"interventions": _INTERVENTION_LIBRARY}


@router.post("/trends")
def get_trends(req: TrendsRequest) -> Any:
    return {"trends": _get_inmem().get_trends(req.user_id, req.metrics, req.window_days)}


@router.get("/patterns/{metric}")
def get_patterns(metric: str, user_id: str = Depends(get_current_user_id)) -> Any:
    return _get_inmem().get_patterns(user_id, metric)


@router.post("/insights/daily")
def daily_insights(req: InsightsRequest) -> Any:
    return {"insights": _get_inmem().get_daily_insights(req.user_id, req.features)}


@router.get("/insights/summary")
def insights_summary(user_id: str = Depends(get_current_user_id)) -> Any:
    engine = _get_inmem()
    pts = engine._user_data(user_id)
    recent_features: dict[str, float] = {}
    metrics = {p.metric for p in pts}
    for m in metrics:
        vals = [p.value for p in pts if p.metric == m]
        if vals:
            recent_features[m] = vals[-1]
    return {
        "user_id": user_id,
        "insights": engine.get_daily_insights(user_id, recent_features),
        "data_points": len(pts),
    }


@router.get("/dashboard")
def get_dashboard(user_id: str = Depends(get_current_user_id)) -> Any:
    return _get_inmem().get_dashboard(user_id)


@router.get("/dashboard/{user_id}")
def get_dashboard_for_user(user_id: str) -> Any:
    return _get_inmem().get_dashboard(user_id)


@router.get("/data/{user_id}/history")
def get_history_for_user(user_id: str, metric: str | None = None, limit: int = 100) -> Any:
    """Data history with explicit user_id in path (SvelteKit frontend pattern)."""
    return {"history": _get_inmem().get_history(user_id, metric, limit)}


@router.get("/insights/{user_id}/summary")
def insights_summary_for_user(user_id: str) -> Any:
    """Insights summary with explicit user_id in path (SvelteKit frontend pattern)."""
    engine = _get_inmem()
    pts = engine._user_data(user_id)
    recent_features: dict[str, float] = {}
    metrics = {p.metric for p in pts}
    for m in metrics:
        vals = [p.value for p in pts if p.metric == m]
        if vals:
            recent_features[m] = vals[-1]
    return {
        "user_id": user_id,
        "insights": engine.get_daily_insights(user_id, recent_features),
        "data_points": len(pts),
    }


@router.get("/patterns/{user_id}/{metric}")
def get_patterns_for_user(user_id: str, metric: str) -> Any:
    """Patterns with explicit user_id in path (SvelteKit frontend pattern)."""
    return _get_inmem().get_patterns(user_id, metric)


@router.get("/model/info")
def model_info() -> Any:
    from fluctara.wellnessai.engine import _FEATURE_WEIGHTS

    return {
        "prediction_types": list(_FEATURE_WEIGHTS.keys()),
        "features": sorted({f for weights in _FEATURE_WEIGHTS.values() for f in weights}),
        "recommendation_types": [t.value for t in RecommendationType],
        "risk_levels": [level.value for level in RiskLevel],
        "version": "1.0.0",
    }
