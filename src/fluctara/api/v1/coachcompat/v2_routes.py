# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Coach Compat: v2 Routes (ai_coach_api.py contract)
"""Coach v2 route handlers: status, recommend, session record/rate,
preferences, stats, insights, progress, goals catalogue."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from .catalogues import _GOALS, _PROTOCOLS, _band_for_hz
from .models import (
    EffectivenessRating,
    PreferenceUpdate,
    RecommendationRequest,
    SessionRecordRequest,
)
from .state import (
    _LOCK,
    _calculate_milestones,
    _compute_stats,
    _get_profile,
    _insights_from_stats,
    _most_effective_goal,
    _most_used_goal,
    _now_iso,
    _profiles,
    _ratings_by_user,
    _recommend_sessions,
    _sessions_by_user,
)

router_v2 = APIRouter(prefix="/api/v2/coach", tags=["coach-v2"])


@router_v2.get("/status")
def coach_v2_status() -> dict[str, Any]:
    with _LOCK:
        user_count = len(_profiles)
        session_count = sum(len(v) for v in _sessions_by_user.values())
    return {
        "service": "ai_coach",
        "version": "1.0.0",
        "available": True,
        "capabilities": [
            "personalized_recommendations",
            "biometric_context",
            "state_assessment",
            "effectiveness_tracking",
            "preference_learning",
            "progress_insights",
        ],
        "user_count": user_count,
        "session_count": session_count,
    }


@router_v2.post("/recommend")
def coach_v2_recommend(request: RecommendationRequest) -> dict[str, Any]:
    biometrics: dict[str, Any] = {}
    if request.state_assessment:
        s = request.state_assessment
        biometrics["stress_level"] = s.stress_level * 10
        biometrics["body_battery"] = s.energy_level * 10
        if s.sleep_quality is not None:
            biometrics["sleep_quality"] = s.sleep_quality * 10
    if request.biometrics:
        for field_name in (
            "hrv_rmssd",
            "hrv_sdnn",
            "heart_rate",
            "body_battery",
            "recovery_score",
        ):
            value = getattr(request.biometrics, field_name)
            if value is not None:
                biometrics[field_name] = value
    if request.requested_goal and request.requested_goal not in _GOALS:
        raise HTTPException(400, f"Unknown goal: {request.requested_goal}")
    result = _recommend_sessions(
        request.user_id,
        biometrics or None,
        request.requested_goal,
        request.num_recommendations,
    )
    for rec in result["recommendations"]:
        rec["coaching_message"] = f"Recommended {rec['goal']} (confidence {rec['confidence']:.2f})."
    return result


@router_v2.get("/quick-recommend/{user_id}")
def coach_v2_quick_recommend(
    user_id: str,
    goal: str | None = Query(None),
    stress: int | None = Query(None, ge=1, le=10),
    energy: int | None = Query(None, ge=1, le=10),
) -> dict[str, Any]:
    if goal and goal not in _GOALS:
        raise HTTPException(400, f"Unknown goal: {goal}")
    biometrics: dict[str, Any] = {}
    if stress is not None:
        biometrics["stress_level"] = stress * 10
    if energy is not None:
        biometrics["body_battery"] = energy * 10
    return _recommend_sessions(user_id, biometrics or None, goal, 3)


@router_v2.post("/session/record")
def coach_v2_record_session(request: SessionRecordRequest) -> dict[str, Any]:
    if request.goal not in _GOALS:
        raise HTTPException(400, f"Unknown goal: {request.goal}")
    entry = {
        "user_id": request.user_id,
        "goal": request.goal,
        "protocol": request.protocol,
        "duration_minutes": request.duration_minutes,
        "frequency_hz": request.frequency_hz,
        "band": _band_for_hz(request.frequency_hz),
        "completed": request.completed,
        "recorded_at": _now_iso(),
    }
    with _LOCK:
        _sessions_by_user.setdefault(request.user_id, []).append(entry)
        total = len(_sessions_by_user[request.user_id])
    return {"status": "recorded", "total_sessions": total, "session": entry}


@router_v2.post("/session/rate")
def coach_v2_rate_session(rating: EffectivenessRating) -> dict[str, Any]:
    base = (rating.rating - 1) / 4.0
    adjustments: list[float] = []
    for value in (
        rating.relaxation_achieved,
        rating.focus_achieved,
        rating.sleep_quality_after,
    ):
        if value is not None:
            adjustments.append(value / 10.0)
    if rating.would_use_again is not None:
        adjustments.append(1.0 if rating.would_use_again else 0.0)
    composite = (base + sum(adjustments) / len(adjustments)) / 2 if adjustments else base
    composite = round(composite, 3)
    entry = {
        "user_id": rating.user_id,
        "goal_or_protocol": rating.goal_or_protocol,
        "rating": rating.rating,
        "composite_score": composite,
        "rated_at": _now_iso(),
    }
    with _LOCK:
        _ratings_by_user.setdefault(rating.user_id, []).append(entry)
    return {
        "status": "recorded",
        "composite_score": composite,
        "feedback_received": bool(rating.feedback),
    }


@router_v2.post("/preferences/update")
def coach_v2_update_preferences(request: PreferenceUpdate) -> dict[str, Any]:
    profile = _get_profile(request.user_id)
    with _LOCK:
        if request.preferred_goals is not None:
            unknown = [g for g in request.preferred_goals if g not in _GOALS]
            if unknown:
                raise HTTPException(400, f"Unknown goals: {unknown}")
            profile["preferred_goals"] = list(request.preferred_goals)
        if request.preferred_duration is not None:
            profile["preferred_duration"] = request.preferred_duration
        if request.time_preferences is not None:
            profile["circadian_preferences"] = dict(request.time_preferences)
        if request.sensitivity_level is not None:
            sensitivity_map = {"low": 0.3, "medium": 0.5, "high": 0.8}
            profile["sensitivity_profile"] = {
                "general": sensitivity_map[request.sensitivity_level],
                "level": request.sensitivity_level,
            }
    return {"status": "updated", "profile": profile}


@router_v2.get("/preferences/{user_id}")
def coach_v2_get_preferences(user_id: str) -> dict[str, Any]:
    return _get_profile(user_id)


@router_v2.get("/stats/{user_id}")
def coach_v2_get_stats(user_id: str) -> dict[str, Any]:
    stats = _compute_stats(user_id)
    stats["insights"] = _insights_from_stats(stats)
    return stats


@router_v2.get("/insights/{user_id}")
def coach_v2_get_insights(user_id: str) -> dict[str, Any]:
    stats = _compute_stats(user_id)
    return {
        "user_id": user_id,
        "insights": _insights_from_stats(stats),
        "generated_at": _now_iso(),
    }


@router_v2.get("/progress/{user_id}")
def coach_v2_get_progress(user_id: str) -> dict[str, Any]:
    stats = _compute_stats(user_id)
    total = stats["total_sessions"]
    avg_effectiveness = stats.get("avg_effectiveness", {})
    overall = sum(avg_effectiveness.values()) / len(avg_effectiveness) if avg_effectiveness else 0.0
    sessions_per_week = stats.get("sessions_per_week", 0.0)
    if sessions_per_week < 2:
        consistency = "building"
    elif sessions_per_week < 5:
        consistency = "good"
    else:
        consistency = "excellent"
    return {
        "user_id": user_id,
        "total_sessions": total,
        "sessions_per_week": sessions_per_week,
        "consistency": consistency,
        "overall_effectiveness": round(overall, 3),
        "goal_effectiveness": avg_effectiveness,
        "days_since_last": stats.get("days_since_last_session"),
        "most_used_goal": _most_used_goal(stats.get("goal_distribution", {})),
        "most_effective_goal": _most_effective_goal(avg_effectiveness),
        "milestones": _calculate_milestones(total),
    }


@router_v2.get("/goals")
def coach_v2_list_goals() -> dict[str, Any]:
    return {"goals": list(_GOALS.values())}


@router_v2.get("/protocols")
def coach_v2_list_protocols() -> dict[str, Any]:
    return {"protocols": _PROTOCOLS}
