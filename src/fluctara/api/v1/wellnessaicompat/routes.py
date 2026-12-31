# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wellness AI Compat: FastAPI Route Handlers
"""FastAPI route handlers for /api/v3/wellness-ai/* compat endpoints.

Personal reports and stored history require explicit PUR-BIOMETRIC consent.
Withdrawal deletes the caller's series and compatibility records. Catalogues
and calculations with no personal values or history stay available.

Predictions and burnout/relapse risk are fixed-weight rules over supplied values and say so;
crisis risk is refused with crisis contacts; a trajectory extrapolates the caller's own recorded
ratings; trends word a change by the rating's direction (rising stress is declining).
"""

from __future__ import annotations

import math
import uuid
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from fluctara.api.retention import checked
from fluctara.api.v1.deps import get_current_user_id, require_same_account
from fluctara.api.v1.privacy import (
    get_rights_store,
    require_biometric_choice,
    require_processing_allowed,
)
from fluctara.privacy.registry import ProcessingAction
from fluctara.privacy.wellness_reports import wellness_lock
from fluctara.wellness.fixed_weight_rules import (
    BASIS,
    CRISIS_RISK_TYPE,
    METHOD,
    UnknownScoreTypeError,
    crisis_risk_refusal,
)
from fluctara.wellness.self_ratings import rating_extrapolation, rating_trend

from .catalogues import (
    _INTERVENTION_LIBRARY,
    _PREDICTION_WEIGHTS,
    _RISK_WEIGHTS,
    _SUPPORTED_METRICS,
)
from .models import (
    BatchDataRequest,
    DataRecordRequest,
    InsightRequest,
    PredictionRequest,
    RecommendationRequest,
    RiskAssessmentRequest,
    RiskMonitorRequest,
    TrajectoryRequest,
    TrendAnalysisRequest,
)
from .state import (
    _LOCK,
    _assess_risk,
    _collect_recommendations,
    _now_iso,
    _predict,
    _user_data,
)

router = APIRouter(prefix="/api/v3/wellness-ai", tags=["wellness-ai"])

#: Most data points kept per account; the oldest are dropped first.
MAX_DATA_POINTS_PER_ACCOUNT = 10_000


def _store(user_id: str, entry: dict[str, Any]) -> None:
    """Append ``entry`` to the account's data, keeping the most recent points; lock held."""
    points = _user_data.setdefault(user_id, [])
    points.append(entry)
    del points[:-MAX_DATA_POINTS_PER_ACCOUNT]


# -----------------------------------------------------------------------------
# Routes — Data
# -----------------------------------------------------------------------------


@router.post("/data/record")
def record_wellness_data(
    request: DataRecordRequest, caller: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Record one 0–10 wellness value for the caller."""
    user_id = require_same_account(request.user_id, caller)
    with wellness_lock(user_id):
        require_biometric_choice(user_id)
        if request.metric not in _SUPPORTED_METRICS:
            raise HTTPException(400, f"Unsupported metric: {request.metric}")
        entry = {
            "data_id": f"wd_{uuid.uuid4().hex[:10]}",
            "user_id": user_id,
            "metric": request.metric,
            "value": request.value,
            "source": request.source,
            "metadata": request.metadata or {},
            "timestamp": _now_iso(),
        }
        with _LOCK:
            _store(user_id, checked(entry))
        return {"success": True, **entry}


@router.post("/data/batch")
def record_batch_data(
    request: BatchDataRequest, caller: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Record up to 500 wellness values for the caller; any invalid point refuses the batch."""
    user_id = require_same_account(request.user_id, caller)
    with wellness_lock(user_id):
        require_biometric_choice(user_id)
        results: list[dict[str, Any]] = []
        for dp in request.data_points:
            metric = dp.get("metric")
            if metric not in _SUPPORTED_METRICS:
                raise HTTPException(400, f"Unsupported metric: {metric}")
            value = dp.get("value", 5.0)
            if (
                isinstance(value, bool)
                or not isinstance(value, int | float)
                or not 0.0 <= value <= 10.0
            ):
                raise HTTPException(400, "Each value must be a number from 0 to 10")
            results.append(
                {
                    "data_id": f"wd_{uuid.uuid4().hex[:10]}",
                    "user_id": user_id,
                    "metric": metric,
                    "value": float(value),
                    "source": dp.get("source", "user_input"),
                    "metadata": dp.get("metadata") or {},
                    "timestamp": _now_iso(),
                }
            )
        # Reject the whole batch before the first write, including on a late oversized point.
        for entry in results:
            checked(entry)
        with _LOCK:
            for entry in results:
                _store(user_id, entry)
        return {"success": True, "recorded_count": len(results), "results": results}


@router.get("/data/{user_id}/history")
def get_data_history(
    user_id: str,
    metric: str | None = None,
    limit: int = Query(100, ge=1, le=1000),
    caller: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the caller's most recent data points, optionally for one metric."""
    require_same_account(user_id, caller)
    require_processing_allowed(caller, "PUR-BIOMETRIC", ProcessingAction.USE, get_rights_store())
    with _LOCK:
        data = list(_user_data.get(user_id, ()))
    if metric is not None:
        data = [dp for dp in data if dp["metric"] == metric]
    data = sorted(data, key=lambda dp: dp["timestamp"], reverse=True)[:limit]
    return {"user_id": user_id, "count": len(data), "data": data}


# -----------------------------------------------------------------------------
# Routes — Predictions
# -----------------------------------------------------------------------------


@router.post("/predict")
def get_predictions(
    request: PredictionRequest, caller: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Score the requested fixed-weight rules from the supplied features."""
    require_same_account(request.user_id, caller)
    if request.features:
        require_biometric_choice(caller)
    try:
        predictions = [_predict(pt, request.features) for pt in request.prediction_types]
    except UnknownScoreTypeError as exc:
        raise HTTPException(400, str(exc)) from None
    return {"success": True, "predictions": predictions}


@router.post("/predict/trajectory")
def get_trajectory(
    request: TrajectoryRequest, caller: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Extrapolate the caller's recorded ratings of one type day by day.

    The trajectory is empty until at least 3 ratings span a day; ``features`` are not used.
    """
    user_id = require_same_account(request.user_id, caller)
    if request.features:
        require_biometric_choice(caller)
    require_processing_allowed(caller, "PUR-BIOMETRIC", ProcessingAction.USE, get_rights_store())
    if request.prediction_type not in _PREDICTION_WEIGHTS:
        raise HTTPException(400, f"Unknown prediction type: {request.prediction_type}")
    with _LOCK:
        readings = [
            dp for dp in _user_data.get(user_id, ()) if dp["metric"] == request.prediction_type
        ]
    summary = rating_extrapolation(request.prediction_type, readings, request.days_ahead)
    return {
        "success": True,
        "prediction_type": request.prediction_type,
        "days_ahead": request.days_ahead,
        "trajectory": [
            {"day": day, "value": value}
            for day, value in enumerate(summary["predicted_values"], start=1)
        ],
        "samples_used": summary["samples_used"],
        "span_days": summary["span_days"],
        "forecast_from": summary["forecast_from"],
        "method": summary["method"],
        "basis": summary["basis"],
    }


@router.get("/predict/types")
def get_prediction_types() -> dict[str, Any]:
    """List the prediction types."""
    return {
        "prediction_types": [
            {"id": key, "name": key.replace("_", " ").title(), "description": BASIS}
            for key in _PREDICTION_WEIGHTS
        ],
        "method": METHOD,
    }


# -----------------------------------------------------------------------------
# Routes — Risk
# -----------------------------------------------------------------------------


@router.post("/risk/assess")
def assess_risk_route(
    request: RiskAssessmentRequest, caller: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Score one risk type from the supplied indicators."""
    require_same_account(request.user_id, caller)
    if request.indicators and request.risk_type != CRISIS_RISK_TYPE:
        require_biometric_choice(caller)
    assessment = _assess_risk(request.risk_type, request.indicators)
    return {"success": True, "assessment": assessment}


@router.get("/risk/types")
def get_risk_types() -> dict[str, Any]:
    """List the scored risk types and their indicators; crisis risk is not scored."""
    return {
        "risk_types": [
            {
                "id": "burnout",
                "name": "Burnout Risk",
                "description": "Fixed-weight rule over work and lifestyle indicators",
                "indicators": list(_RISK_WEIGHTS["burnout"].keys()),
            },
            {
                "id": "relapse",
                "name": "Relapse Risk",
                "description": "Fixed-weight rule over trigger and coping indicators",
                "indicators": list(_RISK_WEIGHTS["relapse"].keys()),
            },
        ],
        "method": METHOD,
        "basis": BASIS,
        "not_scored": ["crisis"],
    }


@router.post("/risk/monitor")
def monitor_risk(
    request: RiskMonitorRequest, caller: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Score several fixed-weight risk rules and report the highest level."""
    require_same_account(request.user_id, caller)
    if CRISIS_RISK_TYPE in request.risk_types:
        raise HTTPException(400, crisis_risk_refusal())
    if request.indicators:
        require_biometric_choice(caller)
    assessments = [_assess_risk(rt, request.indicators) for rt in request.risk_types]
    levels = [a["risk_level"] for a in assessments]
    if "critical" in levels:
        overall = "critical"
    elif "high" in levels:
        overall = "high"
    elif "moderate" in levels:
        overall = "moderate"
    else:
        overall = "low"
    return {
        "success": True,
        "overall_risk_level": overall,
        "assessments": assessments,
        "requires_attention": overall in ("high", "critical"),
        "method": METHOD,
        "basis": BASIS,
    }


# -----------------------------------------------------------------------------
# Routes — Recommendations
# -----------------------------------------------------------------------------


@router.post("/recommendations")
def get_recommendations(
    request: RecommendationRequest, caller: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Recommend interventions for a state, goals and available time."""
    require_same_account(request.user_id, caller)
    if request.current_state or request.preferences:
        require_biometric_choice(caller)
    recs = _collect_recommendations(request.current_state, request.goals, request.available_time)
    return {
        "success": True,
        "recommendation_count": len(recs),
        "recommendations": recs,
    }


@router.get("/recommendations/goals")
def get_available_goals() -> dict[str, Any]:
    """List the recommendation goals."""
    return {
        "goals": [
            {"id": "reduce_stress", "name": "Reduce Stress"},
            {"id": "improve_mood", "name": "Improve Mood"},
            {"id": "sleep_better", "name": "Sleep Better"},
            {"id": "increase_focus", "name": "Increase Focus"},
            {"id": "boost_energy", "name": "Boost Energy"},
            {"id": "build_resilience", "name": "Build Resilience"},
            {"id": "reduce_anxiety", "name": "Reduce Anxiety"},
            {"id": "improve_relationships", "name": "Improve Relationships"},
        ]
    }


@router.get("/recommendations/interventions")
def get_intervention_library() -> dict[str, Any]:
    """Return the intervention library by category."""
    return {
        "categories": list(_INTERVENTION_LIBRARY.keys()),
        "interventions": _INTERVENTION_LIBRARY,
    }


# -----------------------------------------------------------------------------
# Routes — Trends & Patterns
# -----------------------------------------------------------------------------


@router.post("/trends")
def analyse_trends_route(
    request: TrendAnalysisRequest, caller: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Word each metric's change over the window by the metric's direction.

    ``direction`` is the trend (``improving``/``declining`` for a rating with a direction, where
    rising stress or anxiety is declining; ``rising``/``falling`` for others; ``stable``;
    ``insufficient_data``), fitted over the caller's values of the last ``window_days`` days.
    """
    user_id = require_same_account(request.user_id, caller)
    require_processing_allowed(caller, "PUR-BIOMETRIC", ProcessingAction.USE, get_rights_store())
    cutoff = datetime.fromisoformat(_now_iso()) - timedelta(days=request.window_days)
    with _LOCK:
        user_data = [
            dp
            for dp in _user_data.get(user_id, ())
            if datetime.fromisoformat(dp["timestamp"]) >= cutoff
        ]
    trends: dict[str, dict[str, Any]] = {}
    for metric in request.metrics:
        values = [float(dp["value"]) for dp in user_data if dp["metric"] == metric]
        summary = rating_trend(metric, values)
        trends[metric] = {
            "direction": summary["trend"],
            "metric_direction": summary["direction"],
            "change_pct": summary["change_pct"],
            "sample_count": len(values),
            "mean": round(sum(values) / len(values), 2) if values else None,
        }
    return {"success": True, "window_days": request.window_days, "trends": trends}


@router.get("/patterns/{user_id}/{metric}")
def detect_patterns(
    user_id: str, metric: str, caller: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Describe the spread and latest value of one of the caller's metrics."""
    require_same_account(user_id, caller)
    require_processing_allowed(caller, "PUR-BIOMETRIC", ProcessingAction.USE, get_rights_store())
    with _LOCK:
        values = [
            float(dp["value"]) for dp in _user_data.get(user_id, ()) if dp["metric"] == metric
        ]
    if not values:
        return {"success": True, "user_id": user_id, "metric": metric, "patterns": []}
    mean_val = sum(values) / len(values)
    variance = sum((v - mean_val) ** 2 for v in values) / len(values)
    std_dev = math.sqrt(variance)
    patterns: list[str] = []
    if std_dev < 1.0:
        patterns.append("stable")
    elif std_dev > 2.5:
        patterns.append("highly_variable")
    if values[-1] > mean_val + std_dev:
        patterns.append("recent_peak")
    if values[-1] < mean_val - std_dev:
        patterns.append("recent_dip")
    return {
        "success": True,
        "user_id": user_id,
        "metric": metric,
        "mean": round(mean_val, 2),
        "std_dev": round(std_dev, 2),
        "sample_count": len(values),
        "patterns": patterns,
    }


# -----------------------------------------------------------------------------
# Routes — Insights
# -----------------------------------------------------------------------------


@router.post("/insights/daily")
def get_daily_insights(
    request: InsightRequest, caller: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Return rule-based suggestions for the values the caller supplied."""
    user_id = require_same_account(request.user_id, caller)
    if request.features:
        require_biometric_choice(caller)
    features = request.features
    insights: list[str] = []
    if features.get("stress_level", 5.0) > 7:
        insights.append(
            "The stress you rated is above 7 — a breathing or meditation session may help."
        )
    if features.get("sleep_quality", 5.0) < 4:
        insights.append("The sleep quality you rated is below 4 — try a wind-down routine tonight.")
    if features.get("previous_mood", 5.0) < 4:
        insights.append("The mood you rated is below 4 — a brief walk or a call may help.")
    if features.get("previous_energy", 5.0) > 7:
        insights.append("The energy you rated is above 7 — a good time for demanding tasks.")
    if not insights:
        insights.append("None of the values you rated crossed a suggestion threshold.")
    return {
        "success": True,
        "user_id": user_id,
        "insight_count": len(insights),
        "insights": insights,
        "generated_at": _now_iso(),
    }


@router.get("/insights/{user_id}/summary")
def get_insights_summary(
    user_id: str,
    period: str = Query("week"),
    caller: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Summarise the caller's values per metric."""
    require_same_account(user_id, caller)
    require_processing_allowed(caller, "PUR-BIOMETRIC", ProcessingAction.USE, get_rights_store())
    with _LOCK:
        user_data = list(_user_data.get(user_id, ()))
    if not user_data:
        return {
            "user_id": user_id,
            "period": period,
            "message": "No data available for insights",
            "has_data": False,
        }
    by_metric: dict[str, list[float]] = {}
    for dp in user_data:
        by_metric.setdefault(dp["metric"], []).append(float(dp["value"]))
    summary = {
        metric: {
            "average": round(sum(values) / len(values), 2),
            "min": min(values),
            "max": max(values),
            "data_points": len(values),
        }
        for metric, values in by_metric.items()
    }
    return {
        "user_id": user_id,
        "period": period,
        "has_data": True,
        "metrics_tracked": len(summary),
        "summary": summary,
    }


# -----------------------------------------------------------------------------
# Routes — Dashboard
# -----------------------------------------------------------------------------


@router.get("/dashboard/{user_id}")
def get_wellness_dashboard(
    user_id: str, caller: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Return the caller's latest value per metric and fixed-weight scores from them."""
    require_same_account(user_id, caller)
    require_processing_allowed(caller, "PUR-BIOMETRIC", ProcessingAction.USE, get_rights_store())
    with _LOCK:
        user_data = list(_user_data.get(user_id, ()))
    recent_by_metric: dict[str, dict[str, Any]] = {}
    for dp in sorted(user_data, key=lambda x: x["timestamp"], reverse=True):
        if dp["metric"] not in recent_by_metric:
            recent_by_metric[dp["metric"]] = {
                "value": dp["value"],
                "timestamp": dp["timestamp"],
            }
    default_features = {
        "previous_mood": recent_by_metric.get("mood", {}).get("value", 5.0),
        "previous_stress": recent_by_metric.get("stress", {}).get("value", 5.0),
        "sleep_quality": recent_by_metric.get("sleep_quality", {}).get("value", 5.0),
        "previous_energy": recent_by_metric.get("energy", {}).get("value", 5.0),
    }
    predictions = [
        _predict("mood", default_features),
        _predict("stress", default_features),
        _predict("energy", default_features),
    ]
    return {
        "user_id": user_id,
        "current_state": recent_by_metric,
        "predictions": predictions,
        "data_points_total": len(user_data),
        "metrics_tracked": len(recent_by_metric),
        "last_updated": user_data[-1]["timestamp"] if user_data else None,
    }


@router.get("/dashboard/{user_id}/quick-actions")
def get_quick_actions(
    user_id: str,
    available_time: int = Query(15, ge=5, le=60),
    caller: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return up to three interventions for the caller's latest state."""
    require_same_account(user_id, caller)
    require_processing_allowed(caller, "PUR-BIOMETRIC", ProcessingAction.USE, get_rights_store())
    with _LOCK:
        user_data = list(_user_data.get(user_id, ()))
    current_state: dict[str, float] = {}
    for dp in sorted(user_data, key=lambda x: x["timestamp"], reverse=True):
        if dp["metric"] not in current_state:
            current_state[dp["metric"]] = float(dp["value"])
    if not current_state:
        current_state = {"mood": 5.0, "stress": 5.0, "energy": 5.0}
    recs = _collect_recommendations(
        current_state, ["reduce_stress", "improve_mood"], available_time
    )
    return {
        "user_id": user_id,
        "available_time": available_time,
        "quick_actions": recs[:3],
    }


# -----------------------------------------------------------------------------
# Routes — Model info
# -----------------------------------------------------------------------------


@router.get("/model/info")
def get_model_info() -> dict[str, Any]:
    """Describe the fixed-weight rules and the disclaimer."""
    return {
        "model_version": "1.0.0",
        "supported_predictions": list(_PREDICTION_WEIGHTS.keys()),
        "supported_risks": list(_RISK_WEIGHTS.keys()),
        "features_used": list(_PREDICTION_WEIGHTS["mood"].keys()),
        "update_frequency": "Fixed weights; nothing is learned or updated",
        "method": METHOD,
        "basis": BASIS,
        "accuracy_disclaimer": (
            "Predictions are for informational purposes only. Not a substitute for "
            "professional medical advice."
        ),
    }


@router.get("/model/features")
def get_model_features() -> dict[str, Any]:
    """List prediction features and risk indicators."""
    return {
        "prediction_features": {k: list(v.keys()) for k, v in _PREDICTION_WEIGHTS.items()},
        "risk_indicators": {k: list(v.keys()) for k, v in _RISK_WEIGHTS.items()},
    }
