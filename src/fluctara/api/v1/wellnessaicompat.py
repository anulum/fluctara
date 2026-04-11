# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Predictive Wellness AI Standalone Compatibility (Batch C)
"""Standalone-compatible /api/v3/wellness-ai/* routes.

Ports the 20 routes exposed by `add_phase35_endpoints.py` in the CCW
standalone application — data ingestion, predictions with trajectories,
risk assessment, personalised recommendations, trend and pattern
analysis, daily insights, dashboard, quick actions, and model info.

All predictions, risk scoring, and recommendations use closed-form
linear weighting — no ML dependency at the route layer.
"""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime
from threading import RLock
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v3/wellness-ai", tags=["wellness-ai"])


_SUPPORTED_METRICS: set[str] = {
    "mood",
    "stress",
    "energy",
    "focus",
    "sleep_quality",
    "anxiety",
    "happiness",
    "productivity",
}

_PREDICTION_WEIGHTS: dict[str, dict[str, float]] = {
    "mood": {
        "sleep_quality": 0.3,
        "stress_level": -0.4,
        "exercise": 0.2,
        "social_interaction": 0.25,
        "previous_mood": 0.6,
    },
    "stress": {
        "sleep_quality": -0.35,
        "workload": 0.5,
        "exercise": -0.3,
        "meditation_time": -0.4,
        "previous_stress": 0.7,
    },
    "sleep_quality": {
        "stress_level": -0.4,
        "caffeine": -0.3,
        "exercise": 0.35,
        "screen_time": -0.25,
        "previous_sleep": 0.6,
    },
    "energy": {
        "sleep_quality": 0.45,
        "nutrition_quality": 0.3,
        "exercise": 0.35,
        "stress_level": -0.3,
        "previous_energy": 0.5,
    },
    "focus": {
        "sleep_quality": 0.4,
        "stress_level": -0.35,
        "meditation_time": 0.3,
        "breaks_taken": 0.2,
        "previous_focus": 0.55,
    },
}

_RISK_WEIGHTS: dict[str, dict[str, float]] = {
    "burnout": {
        "work_hours": 0.4,
        "stress_level": 0.35,
        "sleep_deficit": 0.3,
        "recovery_time": -0.25,
        "social_isolation": 0.2,
    },
    "relapse": {
        "trigger_exposure": 0.45,
        "coping_skills_used": -0.4,
        "support_system": -0.3,
        "stress_level": 0.35,
        "mood_stability": -0.4,
    },
    "crisis": {
        "distress_level": 0.5,
        "hopelessness": 0.45,
        "social_support": -0.4,
        "coping_ability": -0.35,
    },
}

_INTERVENTION_LIBRARY: dict[str, list[dict[str, Any]]] = {
    "breathing": [
        {"name": "Box Breathing", "duration_min": 5, "goals": ["reduce_stress", "reduce_anxiety"]},
        {
            "name": "4-7-8 Breathing",
            "duration_min": 3,
            "goals": ["reduce_anxiety", "sleep_better"],
        },
    ],
    "movement": [
        {"name": "Walking Break", "duration_min": 10, "goals": ["boost_energy", "improve_mood"]},
        {"name": "Stretching", "duration_min": 5, "goals": ["reduce_stress", "boost_energy"]},
    ],
    "mindfulness": [
        {"name": "Body Scan", "duration_min": 10, "goals": ["reduce_stress", "improve_mood"]},
        {
            "name": "Guided Meditation",
            "duration_min": 15,
            "goals": ["reduce_anxiety", "build_resilience"],
        },
    ],
    "connection": [
        {
            "name": "Call a Friend",
            "duration_min": 15,
            "goals": ["improve_mood", "improve_relationships"],
        },
    ],
}


class DataRecordRequest(BaseModel):
    user_id: str = Field("default_user")
    metric: str
    value: float = Field(..., ge=0.0, le=10.0)
    source: str = "user_input"
    metadata: dict[str, Any] | None = None


class BatchDataRequest(BaseModel):
    user_id: str = "default_user"
    data_points: list[dict[str, Any]]


class PredictionRequest(BaseModel):
    user_id: str = "default_user"
    prediction_types: list[str]
    features: dict[str, float]


class TrajectoryRequest(BaseModel):
    user_id: str = "default_user"
    prediction_type: str
    features: dict[str, float]
    days_ahead: int = Field(7, ge=1, le=30)


class RiskAssessmentRequest(BaseModel):
    user_id: str = "default_user"
    risk_type: str
    indicators: dict[str, float]


class RiskMonitorRequest(BaseModel):
    user_id: str = "default_user"
    risk_types: list[str] = Field(default_factory=lambda: ["burnout", "relapse"])
    indicators: dict[str, float]


class RecommendationRequest(BaseModel):
    user_id: str = "default_user"
    current_state: dict[str, float]
    goals: list[str]
    available_time: int = Field(30, ge=5, le=120)
    preferences: dict[str, Any] | None = None


class TrendAnalysisRequest(BaseModel):
    user_id: str = "default_user"
    metrics: list[str]
    window_days: int = Field(14, ge=7, le=90)


class InsightRequest(BaseModel):
    user_id: str = "default_user"
    features: dict[str, float]


_LOCK = RLock()
_user_data: dict[str, list[dict[str, Any]]] = {}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _predict(prediction_type: str, features: dict[str, float]) -> dict[str, Any]:
    weights = _PREDICTION_WEIGHTS.get(prediction_type)
    if weights is None:
        return {"prediction_type": prediction_type, "value": 5.0, "confidence": 0.3}
    score = 5.0  # neutral baseline
    for feature_name, weight in weights.items():
        score += weight * features.get(feature_name, 5.0)
    clamped = max(0.0, min(10.0, score / 2.0))  # normalise
    return {
        "prediction_type": prediction_type,
        "value": round(clamped, 2),
        "confidence": round(min(1.0, 0.5 + len(features) * 0.05), 3),
    }


def _assess_risk(risk_type: str, indicators: dict[str, float]) -> dict[str, Any]:
    weights = _RISK_WEIGHTS.get(risk_type)
    if weights is None:
        raise HTTPException(400, f"Unknown risk type: {risk_type}")
    score = 0.0
    for name, weight in weights.items():
        score += weight * indicators.get(name, 5.0)
    normalised = max(0.0, min(100.0, score * 10.0))
    if normalised < 25:
        level = "low"
    elif normalised < 50:
        level = "moderate"
    elif normalised < 75:
        level = "high"
    else:
        level = "critical"
    return {
        "risk_type": risk_type,
        "score": round(normalised, 1),
        "risk_level": level,
        "contributing_factors": [
            {"indicator": k, "value": v, "weight": weights[k]}
            for k, v in sorted(
                ((name, value) for name, value in indicators.items() if name in weights),
                key=lambda item: -abs(weights[item[0]]),
            )
        ][:3],
        "assessed_at": _now_iso(),
    }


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


def _collect_recommendations(
    current_state: dict[str, float], goals: list[str], available_time: int
) -> list[dict[str, Any]]:
    matches: list[dict[str, Any]] = []
    for category, items in _INTERVENTION_LIBRARY.items():
        for item in items:
            if item["duration_min"] > available_time:
                continue
            if not set(item["goals"]).intersection(goals):
                continue
            score = 0.5
            if current_state.get("stress", 5.0) > 6 and "reduce_stress" in item["goals"]:
                score += 0.25
            if current_state.get("mood", 5.0) < 4 and "improve_mood" in item["goals"]:
                score += 0.25
            matches.append(
                {
                    "category": category,
                    "name": item["name"],
                    "duration_min": item["duration_min"],
                    "goals": item["goals"],
                    "score": round(score, 3),
                }
            )
    matches.sort(key=lambda r: -float(r["score"]))
    return matches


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
