# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wellness AI Compat: FastAPI Route Handlers
"""FastAPI route handlers for /api/v3/wellness-ai/* compat endpoints."""

from __future__ import annotations

import math
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Query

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


# -----------------------------------------------------------------------------
# Routes — Data
# -----------------------------------------------------------------------------


@router.post("/data/record")
def record_wellness_data(request: DataRecordRequest) -> dict[str, Any]:
    if request.metric not in _SUPPORTED_METRICS:
        raise HTTPException(400, f"Unsupported metric: {request.metric}")
    entry = {
        "data_id": f"wd_{uuid.uuid4().hex[:10]}",
        "user_id": request.user_id,
        "metric": request.metric,
        "value": request.value,
        "source": request.source,
        "metadata": request.metadata or {},
        "timestamp": _now_iso(),
    }
    with _LOCK:
        _user_data.setdefault(request.user_id, []).append(entry)
    return {"success": True, **entry}


@router.post("/data/batch")
def record_batch_data(request: BatchDataRequest) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    for dp in request.data_points:
        metric = dp.get("metric")
        if metric not in _SUPPORTED_METRICS:
            raise HTTPException(400, f"Unsupported metric: {metric}")
        entry = {
            "data_id": f"wd_{uuid.uuid4().hex[:10]}",
            "user_id": request.user_id,
            "metric": metric,
            "value": float(dp.get("value", 5.0)),
            "source": dp.get("source", "user_input"),
            "metadata": dp.get("metadata") or {},
            "timestamp": _now_iso(),
        }
        with _LOCK:
            _user_data.setdefault(request.user_id, []).append(entry)
        results.append(entry)
    return {"success": True, "recorded_count": len(results), "results": results}


@router.get("/data/{user_id}/history")
def get_data_history(
    user_id: str,
    metric: str | None = None,
    limit: int = Query(100, ge=1, le=1000),
) -> dict[str, Any]:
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
def get_predictions(request: PredictionRequest) -> dict[str, Any]:
    predictions = [_predict(pt, request.features) for pt in request.prediction_types]
    return {"success": True, "predictions": predictions}


@router.post("/predict/trajectory")
def get_trajectory(request: TrajectoryRequest) -> dict[str, Any]:
    base = _predict(request.prediction_type, request.features)
    trajectory = []
    for day in range(1, request.days_ahead + 1):
        # Deterministic damped oscillation around the base value
        wobble = math.sin(day * 0.5) * 0.3
        value = max(0.0, min(10.0, base["value"] + wobble))
        trajectory.append({"day": day, "value": round(value, 2)})
    return {
        "success": True,
        "prediction_type": request.prediction_type,
        "days_ahead": request.days_ahead,
        "trajectory": trajectory,
    }


@router.get("/predict/types")
def get_prediction_types() -> dict[str, Any]:
    return {
        "prediction_types": [
            {"id": "mood", "name": "Mood", "description": "Predict future mood levels"},
            {"id": "stress", "name": "Stress", "description": "Predict stress levels"},
            {
                "id": "sleep_quality",
                "name": "Sleep Quality",
                "description": "Predict sleep quality",
            },
            {"id": "energy", "name": "Energy", "description": "Predict energy levels"},
            {
                "id": "focus",
                "name": "Focus",
                "description": "Predict focus and concentration",
            },
        ]
    }


# -----------------------------------------------------------------------------
# Routes — Risk
# -----------------------------------------------------------------------------


@router.post("/risk/assess")
def assess_risk_route(request: RiskAssessmentRequest) -> dict[str, Any]:
    assessment = _assess_risk(request.risk_type, request.indicators)
    return {"success": True, "assessment": assessment}


@router.get("/risk/types")
def get_risk_types() -> dict[str, Any]:
    return {
        "risk_types": [
            {
                "id": "burnout",
                "name": "Burnout Risk",
                "description": "Risk of burnout from work and lifestyle factors",
                "indicators": list(_RISK_WEIGHTS["burnout"].keys()),
            },
            {
                "id": "relapse",
                "name": "Relapse Risk",
                "description": "Risk of symptom relapse",
                "indicators": list(_RISK_WEIGHTS["relapse"].keys()),
            },
            {
                "id": "crisis",
                "name": "Crisis Risk",
                "description": "Risk of mental health crisis",
                "indicators": list(_RISK_WEIGHTS["crisis"].keys()),
            },
        ]
    }


@router.post("/risk/monitor")
def monitor_risk(request: RiskMonitorRequest) -> dict[str, Any]:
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
    }


# -----------------------------------------------------------------------------
# Routes — Recommendations
# -----------------------------------------------------------------------------


@router.post("/recommendations")
def get_recommendations(request: RecommendationRequest) -> dict[str, Any]:
    recs = _collect_recommendations(request.current_state, request.goals, request.available_time)
    return {
        "success": True,
        "recommendation_count": len(recs),
        "recommendations": recs,
    }


@router.get("/recommendations/goals")
def get_available_goals() -> dict[str, Any]:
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
    return {
        "categories": list(_INTERVENTION_LIBRARY.keys()),
        "interventions": _INTERVENTION_LIBRARY,
    }


# -----------------------------------------------------------------------------
# Routes — Trends & Patterns
# -----------------------------------------------------------------------------


@router.post("/trends")
def analyse_trends_route(request: TrendAnalysisRequest) -> dict[str, Any]:
    trends: dict[str, dict[str, Any]] = {}
    with _LOCK:
        user_data = list(_user_data.get(request.user_id, ()))
    for metric in request.metrics:
        values = [float(dp["value"]) for dp in user_data if dp["metric"] == metric]
        if len(values) < 2:
            trends[metric] = {"direction": "insufficient_data", "sample_count": len(values)}
            continue
        first_half = values[: len(values) // 2] or [values[0]]
        second_half = values[len(values) // 2 :]
        avg_first = sum(first_half) / len(first_half)
        avg_second = sum(second_half) / len(second_half)
        delta = avg_second - avg_first
        if delta > 0.5:
            direction = "improving"
        elif delta < -0.5:
            direction = "declining"
        else:
            direction = "stable"
        trends[metric] = {
            "direction": direction,
            "delta": round(delta, 2),
            "sample_count": len(values),
            "mean": round(sum(values) / len(values), 2),
        }
    return {"success": True, "window_days": request.window_days, "trends": trends}


@router.get("/patterns/{user_id}/{metric}")
def detect_patterns(user_id: str, metric: str) -> dict[str, Any]:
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
def get_daily_insights(request: InsightRequest) -> dict[str, Any]:
    features = request.features
    insights: list[str] = []
    if features.get("stress_level", 5.0) > 7:
        insights.append("High stress detected — consider a breathing or meditation session.")
    if features.get("sleep_quality", 5.0) < 4:
        insights.append("Sleep quality is low — prioritise a wind-down routine tonight.")
    if features.get("previous_mood", 5.0) < 4:
        insights.append("Mood is below baseline — try a brief walk or social connection.")
    if features.get("previous_energy", 5.0) > 7:
        insights.append("Energy is high — use this time for demanding tasks or exercise.")
    if not insights:
        insights.append("All wellness indicators look balanced today.")
    return {
        "success": True,
        "user_id": request.user_id,
        "insight_count": len(insights),
        "insights": insights,
        "generated_at": _now_iso(),
    }


@router.get("/insights/{user_id}/summary")
def get_insights_summary(
    user_id: str,
    period: str = Query("week"),
) -> dict[str, Any]:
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
def get_wellness_dashboard(user_id: str) -> dict[str, Any]:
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
) -> dict[str, Any]:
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
    return {
        "model_version": "1.0.0",
        "supported_predictions": list(_PREDICTION_WEIGHTS.keys()),
        "supported_risks": list(_RISK_WEIGHTS.keys()),
        "features_used": list(_PREDICTION_WEIGHTS["mood"].keys()),
        "update_frequency": "Real-time with batch learning",
        "accuracy_disclaimer": (
            "Predictions are for informational purposes only. Not a substitute for "
            "professional medical advice."
        ),
    }


@router.get("/model/features")
def get_model_features() -> dict[str, Any]:
    return {
        "prediction_features": {k: list(v.keys()) for k, v in _PREDICTION_WEIGHTS.items()},
        "risk_indicators": {k: list(v.keys()) for k, v in _RISK_WEIGHTS.items()},
    }
