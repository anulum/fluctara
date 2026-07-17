# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wellnessai
"""REST endpoints for predictive wellness AI: data, predictions, risk, recommendations.

Persistence
-----------
Each user's recorded wellness time series is ORM-backed (``GenericStore``,
engine ``"wellnessai"``): every route that reads or writes user data resolves a
request-scoped ``WellnessAI`` suite behind ``Depends(get_db)``, so recorded
metrics survive restarts. The former module-global in-memory suite is gone. The
stateless catalogues (prediction/risk types, goals, interventions, model info)
hold no per-user data and read module constants directly.
"""

from __future__ import annotations

import contextlib
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import get_db
from fluctara.wellnessai.suite import (
    PredictionType,
    RecommendationType,
    RiskLevel,
    WellnessAI,
)

router = APIRouter(prefix="/api/v1/wellnessai", tags=["wellnessai"])


def _suite(db: Session = Depends(get_db)) -> WellnessAI:
    """Request-scoped ORM-backed wellness suite."""
    return WellnessAI(db=db)


class RecordDataRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    metric: str
    value: float
    source: str = "manual"


class BatchDataPoint(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    metric: str
    value: float
    source: str = "manual"
    timestamp: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class BatchRequest(BaseModel):
    data_points: list[BatchDataPoint]


class PredictRequest(BaseModel):
    types: list[str] = Field(default_factory=lambda: ["mood", "stress", "sleep"])
    features: dict[str, float] = Field(default_factory=dict)


class TrajectoryRequest(BaseModel):
    types: list[str] = Field(default_factory=lambda: ["mood", "stress"])
    features: dict[str, float] = Field(default_factory=dict)
    days_ahead: int = Field(7, ge=1, le=30)


class RiskRequest(BaseModel):
    risk_type: str = "burnout"
    indicators: dict[str, float] = Field(default_factory=dict)


class RecommendRequest(BaseModel):
    goals: list[str] = Field(default_factory=lambda: ["stress", "sleep"])
    available_time: int | None = None
    features: dict[str, float] = Field(default_factory=dict)


class TrendsRequest(BaseModel):
    metrics: list[str] = Field(default_factory=lambda: ["mood", "stress"])
    window_days: int = Field(14, ge=1, le=90)


class InsightsRequest(BaseModel):
    features: dict[str, float] = Field(default_factory=dict)


@router.post("/data/record")
def record_data(
    req: RecordDataRequest,
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    return suite.record_data(user_id, req.metric, req.value, req.source)


@router.post("/data/batch")
def record_batch(
    req: BatchRequest,
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    points = [p.model_dump() for p in req.data_points]
    return suite.record_batch(user_id, points)


@router.get("/data/history")
def get_history(
    user_id: str = Depends(get_current_user_id),
    metric: str | None = None,
    limit: int = 100,
    suite: WellnessAI = Depends(_suite),
) -> Any:
    return {"history": suite.get_history(user_id, metric, limit)}


@router.post("/predict")
def get_predictions(
    req: PredictRequest,
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    return {"predictions": suite.get_predictions(user_id, req.types, req.features)}


@router.post("/predict/trajectory")
def get_trajectory(
    req: TrajectoryRequest,
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    return {"trajectory": suite.get_trajectory(user_id, req.types, req.features, req.days_ahead)}


@router.get("/predict/types")
def prediction_types() -> Any:
    return {"types": [t.value for t in PredictionType]}


@router.post("/risk/assess")
def assess_risk(
    req: RiskRequest,
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    try:
        return suite.get_risk(user_id, req.risk_type, req.indicators)
    except KeyError as exc:
        raise HTTPException(400, str(exc)) from None


@router.get("/risk/types")
def risk_types() -> Any:
    return {"types": list(_RISK_CONFIGS := {"burnout", "relapse", "crisis"})}


@router.post("/risk/monitor")
def monitor_risk(
    req: RiskRequest,
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    """Assess all known risk types for a user."""
    results = []
    for rtype in ("burnout", "relapse", "crisis"):
        with contextlib.suppress(KeyError):
            results.append(suite.get_risk(user_id, rtype, req.indicators))
    return {"assessments": results}


@router.post("/recommendations")
def get_recommendations(
    req: RecommendRequest,
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    return {
        "recommendations": suite.get_recommendations(
            user_id, req.goals, req.available_time, req.features
        )
    }


@router.get("/recommendations/goals")
def available_goals() -> Any:
    return {
        "goals": ["mood", "stress", "sleep", "energy", "focus", "anxiety", "burnout", "relapse"]
    }


@router.get("/recommendations/interventions")
def list_interventions() -> Any:
    from fluctara.wellnessai.suite import _INTERVENTION_LIBRARY

    return {"interventions": _INTERVENTION_LIBRARY}


@router.post("/trends")
def get_trends(
    req: TrendsRequest,
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    return {"trends": suite.get_trends(user_id, req.metrics, req.window_days)}


@router.get("/patterns/{metric}")
def get_patterns(
    metric: str,
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    return suite.get_patterns(user_id, metric)


@router.post("/insights/daily")
def daily_insights(
    req: InsightsRequest,
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    return {"insights": suite.get_daily_insights(user_id, req.features)}


def _recent_features(suite: WellnessAI, user_id: str) -> tuple[dict[str, float], int]:
    """Latest value per tracked metric plus the total point count for a user."""
    pts = suite._user_data(user_id)
    recent_features: dict[str, float] = {}
    for m in {p.metric for p in pts}:
        vals = [p.value for p in pts if p.metric == m]
        if vals:
            recent_features[m] = vals[-1]
    return recent_features, len(pts)


@router.get("/insights/summary")
def insights_summary(
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    recent_features, n = _recent_features(suite, user_id)
    return {
        "user_id": user_id,
        "insights": suite.get_daily_insights(user_id, recent_features),
        "data_points": n,
    }


@router.get("/dashboard")
def get_dashboard(
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    return suite.get_dashboard(user_id)


@router.get("/dashboard/{path_user_id}")
def get_dashboard_for_user(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    # The path segment is ignored; a caller only ever reads their own dashboard.
    del path_user_id
    return suite.get_dashboard(user_id)


@router.get("/data/{path_user_id}/history")
def get_history_for_user(
    path_user_id: str,
    metric: str | None = None,
    limit: int = 100,
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    """Data history; the path user_id is ignored in favour of the token user."""
    del path_user_id
    return {"history": suite.get_history(user_id, metric, limit)}


@router.get("/insights/{path_user_id}/summary")
def insights_summary_for_user(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    """Insights summary; the path user_id is ignored in favour of the token user."""
    del path_user_id
    recent_features, n = _recent_features(suite, user_id)
    return {
        "user_id": user_id,
        "insights": suite.get_daily_insights(user_id, recent_features),
        "data_points": n,
    }


@router.get("/patterns/{path_user_id}/{metric}")
def get_patterns_for_user(
    path_user_id: str,
    metric: str,
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    """Patterns; the path user_id is ignored in favour of the token user."""
    del path_user_id
    return suite.get_patterns(user_id, metric)


@router.get("/model/info")
def model_info() -> Any:
    from fluctara.wellnessai.suite import _FEATURE_WEIGHTS

    return {
        "prediction_types": list(_FEATURE_WEIGHTS.keys()),
        "features": sorted({f for weights in _FEATURE_WEIGHTS.values() for f in weights}),
        "recommendation_types": [t.value for t in RecommendationType],
        "risk_levels": [level.value for level in RiskLevel],
        "version": "1.0.0",
    }
