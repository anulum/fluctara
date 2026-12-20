# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wellnessai
"""REST endpoints for recorded wellness values, trends, fixed-weight scores and suggestions.

Personal reports and stored history require explicit PUR-BIOMETRIC consent.
Withdrawal deletes the caller's series and compatibility records. Catalogues
and calculations with no personal values or history stay available.

**Honesty (lead first):**
- Nothing here is learned. Predictions and burnout/relapse risk are hand-weighted rules over the
  values in the request; every result carries ``method`` and ``basis``.
- Crisis risk is not scored: a request for it is refused with 400 and crisis contacts.
- A trajectory extrapolates the caller's own recorded values; a type without at least 3 values
  spanning a day is listed in ``insufficient_history``.
- Trends word a change by the metric's direction: rising stress is ``declining``.

Persistence
-----------
Each user's recorded wellness time series is ORM-backed (``GenericStore``, engine
``"wellnessai"``) and capped at 10 000 points per account; every route that reads or writes user
data resolves a request-scoped ``WellnessAI`` suite behind ``Depends(get_db)``. The catalogues
hold no per-user data.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.orm import Session

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import (
    get_rights_store,
    require_biometric_choice,
    require_processing_allowed,
)
from fluctara.db.deps import get_db
from fluctara.privacy.registry import ProcessingAction
from fluctara.privacy.wellness_reports import wellness_lock
from fluctara.wellness.fixed_weight_rules import (
    BASIS,
    CRISIS_RISK_TYPE,
    METHOD,
    UnknownScoreTypeError,
    crisis_risk_refusal,
)
from fluctara.wellnessai.suite import (
    _FEATURE_WEIGHTS,
    _INTERVENTION_LIBRARY,
    _RISK_CONFIGS,
    CrisisRiskNotScoredError,
    PredictionType,
    RecommendationType,
    RiskLevel,
    WellnessAI,
)

router = APIRouter(prefix="/api/v1/wellnessai", tags=["wellnessai"])

MetricId = Annotated[str, StringConstraints(min_length=1, max_length=64)]
Features = Annotated[dict[MetricId, float], Field(max_length=64)]
Limit = Annotated[int, Query(ge=1, le=1000)]


def _suite(db: Session = Depends(get_db)) -> WellnessAI:
    """Request-scoped ORM-backed wellness suite."""
    return WellnessAI(db=db)


class _Body(BaseModel):
    """Request body refusing non-finite numbers."""

    model_config = ConfigDict(allow_inf_nan=False)


class RecordDataRequest(_Body):
    """One value of a metric."""

    metric: MetricId
    value: float = Field(ge=-1_000_000, le=1_000_000)
    source: str = Field("manual", max_length=64)


class BatchDataPoint(_Body):
    """One value of a metric at its own time (ISO-8601), or now."""

    metric: MetricId
    value: float = Field(ge=-1_000_000, le=1_000_000)
    source: str = Field("manual", max_length=64)
    timestamp: datetime | None = None
    metadata: dict[MetricId, Any] = Field(default_factory=dict, max_length=32)


class BatchRequest(_Body):
    """Up to 500 values."""

    data_points: list[BatchDataPoint] = Field(max_length=500)


class PredictRequest(_Body):
    """Score types and the feature values they weight."""

    types: list[MetricId] = Field(
        default_factory=lambda: ["mood", "stress", "sleep"], max_length=16
    )
    features: Features = Field(default_factory=dict)


class TrajectoryRequest(_Body):
    """Metrics to extrapolate from recorded values over 1–30 days."""

    types: list[MetricId] = Field(default_factory=lambda: ["mood", "stress"], max_length=16)
    days_ahead: int = Field(7, ge=1, le=30)


class RiskRequest(_Body):
    """Risk type and its indicators (0–10)."""

    risk_type: MetricId = "burnout"
    indicators: Features = Field(default_factory=dict)


class RecommendRequest(_Body):
    """Goals, available minutes and optional feature values."""

    goals: list[MetricId] = Field(default_factory=lambda: ["stress", "sleep"], max_length=16)
    available_time: int | None = Field(None, ge=0, le=1440)
    features: Features = Field(default_factory=dict)


class TrendsRequest(_Body):
    """Metrics and the window in days."""

    metrics: list[MetricId] = Field(default_factory=lambda: ["mood", "stress"], max_length=16)
    window_days: int = Field(14, ge=1, le=90)


class InsightsRequest(_Body):
    """Feature values to check against the suggestion thresholds."""

    features: Features = Field(default_factory=dict)


@router.post("/data/record")
def record_data(
    req: RecordDataRequest,
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    """Record one value for the caller."""
    with wellness_lock(user_id):
        require_biometric_choice(user_id)
        return suite.record_data(user_id, req.metric, req.value, req.source)


@router.post("/data/batch")
def record_batch(
    req: BatchRequest,
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    """Record up to 500 values for the caller."""
    with wellness_lock(user_id):
        require_biometric_choice(user_id)
        return suite.record_batch(user_id, [p.model_dump() for p in req.data_points])


@router.get("/data/history")
def get_history(
    user_id: str = Depends(get_current_user_id),
    metric: Annotated[str | None, Query(max_length=64)] = None,
    limit: Limit = 100,
    suite: WellnessAI = Depends(_suite),
) -> Any:
    """Return the caller's latest recorded values."""
    require_processing_allowed(user_id, "PUR-BIOMETRIC", ProcessingAction.USE, get_rights_store())
    return {"history": suite.get_history(user_id, metric, limit)}


@router.post("/predict")
def get_predictions(
    req: PredictRequest,
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    """Return fixed-weight scores of the supplied features."""
    if req.features:
        require_biometric_choice(user_id)
    try:
        return {"predictions": suite.get_predictions(user_id, req.types, req.features)}
    except UnknownScoreTypeError as exc:
        raise HTTPException(400, str(exc)) from None


@router.post("/predict/trajectory")
def get_trajectory(
    req: TrajectoryRequest,
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    """Extrapolate the caller's recorded values of each type day by day."""
    require_processing_allowed(user_id, "PUR-BIOMETRIC", ProcessingAction.USE, get_rights_store())
    return suite.get_trajectory(user_id, req.types, req.days_ahead)


@router.get("/predict/types")
def prediction_types() -> Any:
    """Return the fixed-weight score types."""
    return {"types": [t.value for t in PredictionType], "method": METHOD, "basis": BASIS}


@router.post("/risk/assess")
def assess_risk(
    req: RiskRequest,
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    """Return a fixed-weight risk score; crisis risk is refused with crisis contacts."""
    if req.indicators and req.risk_type != CRISIS_RISK_TYPE:
        require_biometric_choice(user_id)
    try:
        return suite.get_risk(user_id, req.risk_type, req.indicators)
    except CrisisRiskNotScoredError:
        raise HTTPException(400, crisis_risk_refusal()) from None
    except UnknownScoreTypeError as exc:
        raise HTTPException(400, str(exc)) from None


@router.get("/risk/types")
def risk_types() -> Any:
    """Return the scored risk types; crisis risk is not scored."""
    return {"types": list(_RISK_CONFIGS), "not_scored": ["crisis"], "basis": BASIS}


@router.post("/risk/monitor")
def monitor_risk(
    req: RiskRequest,
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    """Return every scored risk type for the supplied indicators."""
    if req.indicators:
        require_biometric_choice(user_id)
    return {
        "assessments": [suite.get_risk(user_id, rtype, req.indicators) for rtype in _RISK_CONFIGS]
    }


@router.post("/recommendations")
def get_recommendations(
    req: RecommendRequest,
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    """Return recommendations for the goals."""
    if req.features:
        require_biometric_choice(user_id)
    return {
        "recommendations": suite.get_recommendations(
            user_id, req.goals, req.available_time, req.features
        )
    }


@router.get("/recommendations/goals")
def available_goals() -> Any:
    """Return the recommendation goals."""
    return {
        "goals": ["mood", "stress", "sleep", "energy", "focus", "anxiety", "burnout", "relapse"]
    }


@router.get("/recommendations/interventions")
def list_interventions() -> Any:
    """Return the intervention library."""
    return {"interventions": _INTERVENTION_LIBRARY}


@router.post("/trends")
def get_trends(
    req: TrendsRequest,
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    """Return the direction-aware trend of each metric."""
    require_processing_allowed(user_id, "PUR-BIOMETRIC", ProcessingAction.USE, get_rights_store())
    return {"trends": suite.get_trends(user_id, req.metrics, req.window_days)}


@router.get("/patterns/{metric}")
def get_patterns(
    metric: str,
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    """Return the weekday averages of one metric."""
    require_processing_allowed(user_id, "PUR-BIOMETRIC", ProcessingAction.USE, get_rights_store())
    return suite.get_patterns(user_id, metric)


@router.post("/insights/daily")
def daily_insights(
    req: InsightsRequest,
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    """Return threshold suggestions for supplied values."""
    if req.features:
        require_biometric_choice(user_id)
    return {"insights": suite.get_daily_insights(user_id, req.features)}


def _recent_features(suite: WellnessAI, user_id: str) -> tuple[dict[str, float], int]:
    """Latest value per tracked metric plus the total point count for a user."""
    pts = suite._user_data(user_id)
    recent_features: dict[str, float] = {}
    for m in {p.metric for p in pts}:
        vals = [p.value for p in pts if p.metric == m]
        recent_features[m] = vals[-1]
    return recent_features, len(pts)


@router.get("/insights/summary")
def insights_summary(
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    """Return threshold suggestions for the caller's latest values."""
    require_processing_allowed(user_id, "PUR-BIOMETRIC", ProcessingAction.USE, get_rights_store())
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
    """Return the caller's metrics, latest values and recorded span."""
    require_processing_allowed(user_id, "PUR-BIOMETRIC", ProcessingAction.USE, get_rights_store())
    return suite.get_dashboard(user_id)


@router.get("/dashboard/{path_user_id}")
def get_dashboard_for_user(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    """Return the caller's dashboard; the path segment is ignored."""
    del path_user_id
    require_processing_allowed(user_id, "PUR-BIOMETRIC", ProcessingAction.USE, get_rights_store())
    return suite.get_dashboard(user_id)


@router.get("/data/{path_user_id}/history")
def get_history_for_user(
    path_user_id: str,
    metric: Annotated[str | None, Query(max_length=64)] = None,
    limit: Limit = 100,
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    """Return data history; the path user_id is ignored in favour of the token user."""
    del path_user_id
    require_processing_allowed(user_id, "PUR-BIOMETRIC", ProcessingAction.USE, get_rights_store())
    return {"history": suite.get_history(user_id, metric, limit)}


@router.get("/insights/{path_user_id}/summary")
def insights_summary_for_user(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    suite: WellnessAI = Depends(_suite),
) -> Any:
    """Insights summary; the path user_id is ignored in favour of the token user."""
    del path_user_id
    require_processing_allowed(user_id, "PUR-BIOMETRIC", ProcessingAction.USE, get_rights_store())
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
    require_processing_allowed(user_id, "PUR-BIOMETRIC", ProcessingAction.USE, get_rights_store())
    return suite.get_patterns(user_id, metric)


@router.get("/model/info")
def model_info() -> Any:
    """Describe the fixed-weight rules: types, features, recommendation types and levels."""
    return {
        "prediction_types": list(_FEATURE_WEIGHTS.keys()),
        "features": sorted({f for weights in _FEATURE_WEIGHTS.values() for f in weights}),
        "recommendation_types": [t.value for t in RecommendationType],
        "risk_levels": [level.value for level in RiskLevel],
        "version": "1.0.0",
        "method": METHOD,
        "basis": BASIS,
    }
