# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Coach Compat: v2 Routes (ai_coach_api.py contract)
"""Version two coaching routes.

Coach v2 route handlers: status, recommend, session record/rate, preferences, stats,
insights, progress, goals catalogue.

The legacy wire format names the account with ``user_id`` in the path or body. The
token is authoritative: naming another account is refused with 403 and naming none
acts on the caller.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from fluctara.api.v1.deps import get_current_user_id, require_same_account
from fluctara.api.v1.privacy import require_biometric_choice

from .catalogues import _GOALS, _PROTOCOLS, _band_for_hz
from .models import (
    EffectivenessRating,
    PreferenceUpdate,
    RecommendationRequest,
    SessionRecordRequest,
)
from .state import (
    _LOCK,
    _append_bounded,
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
    _v3_sessions_by_user,
)

router_v2 = APIRouter(prefix="/api/v2/coach", tags=["coach-v2"])


@router_v2.get("/status")
def coach_v2_status(caller: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Report capabilities and the caller's profile and retained v2 and v3 session counts."""
    with _LOCK:
        user_count = int(caller in _profiles)
        session_count = len(_sessions_by_user.get(caller, ())) + len(
            _v3_sessions_by_user.get(caller, ())
        )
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
def coach_v2_recommend(
    request: RecommendationRequest,
    caller: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Rank goals for the caller from the self-assessment, readings and requested goal.

    Readings need the biometric choice; the self-assessment does not.
    """
    user_id = require_same_account(request.user_id, caller)
    if request.biometrics is not None:
        require_biometric_choice(user_id)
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
        user_id,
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
    caller: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return three recommendations for the caller from a goal and 1–10 stress and energy."""
    account = require_same_account(user_id, caller)
    if goal and goal not in _GOALS:
        raise HTTPException(400, f"Unknown goal: {goal}")
    biometrics: dict[str, Any] = {}
    if stress is not None:
        biometrics["stress_level"] = stress * 10
    if energy is not None:
        biometrics["body_battery"] = energy * 10
    return _recommend_sessions(account, biometrics or None, goal, 3)


@router_v2.post("/session/record")
def coach_v2_record_session(
    request: SessionRecordRequest,
    caller: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Record a session for the caller and return how many are held."""
    user_id = require_same_account(request.user_id, caller)
    if request.goal not in _GOALS:
        raise HTTPException(400, f"Unknown goal: {request.goal}")
    entry = {
        "user_id": user_id,
        "goal": request.goal,
        "protocol": request.protocol,
        "duration_minutes": request.duration_minutes,
        "frequency_hz": request.frequency_hz,
        "band": _band_for_hz(request.frequency_hz),
        "completed": request.completed,
        "recorded_at": _now_iso(),
    }
    with _LOCK:
        total = _append_bounded(_sessions_by_user, user_id, entry)
    return {"status": "recorded", "total_sessions": total, "session": entry}


@router_v2.post("/session/rate")
def coach_v2_rate_session(
    rating: EffectivenessRating,
    caller: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Store the caller's rating with a 0–1 composite of the rating and outcome scores."""
    user_id = require_same_account(rating.user_id, caller)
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
        "user_id": user_id,
        "goal_or_protocol": rating.goal_or_protocol,
        "rating": rating.rating,
        "composite_score": composite,
        "rated_at": _now_iso(),
    }
    with _LOCK:
        _append_bounded(_ratings_by_user, user_id, entry)
    return {
        "status": "recorded",
        "composite_score": composite,
        "feedback_received": bool(rating.feedback),
    }


@router_v2.post("/preferences/update")
def coach_v2_update_preferences(
    request: PreferenceUpdate,
    caller: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Change the given fields of the caller's profile; unknown goals are a 400."""
    user_id = require_same_account(request.user_id, caller)
    if request.preferred_goals is not None:
        unknown = [g for g in request.preferred_goals if g not in _GOALS]
        if unknown:
            raise HTTPException(400, f"Unknown goals: {unknown}")
    profile = _get_profile(user_id)
    with _LOCK:
        if request.preferred_goals is not None:
            profile["preferred_goals"] = list(dict.fromkeys(request.preferred_goals))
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
def coach_v2_get_preferences(
    user_id: str,
    caller: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the caller's profile, created with defaults on first read."""
    return _get_profile(require_same_account(user_id, caller))


@router_v2.get("/stats/{user_id}")
def coach_v2_get_stats(
    user_id: str,
    caller: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the caller's session statistics with rule-based insights."""
    stats = _compute_stats(require_same_account(user_id, caller))
    stats["insights"] = _insights_from_stats(stats)
    return stats


@router_v2.get("/insights/{user_id}")
def coach_v2_get_insights(
    user_id: str,
    caller: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return rule-based insights from the caller's session statistics."""
    account = require_same_account(user_id, caller)
    stats = _compute_stats(account)
    return {
        "user_id": account,
        "insights": _insights_from_stats(stats),
        "generated_at": _now_iso(),
    }


@router_v2.get("/progress/{user_id}")
def coach_v2_get_progress(
    user_id: str,
    caller: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the caller's cadence tier, effectiveness by goal and session milestones."""
    account = require_same_account(user_id, caller)
    stats = _compute_stats(account)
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
        "user_id": account,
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
    """List the goal catalogue with each goal's band and frequency range."""
    return {"goals": list(_GOALS.values())}


@router_v2.get("/protocols")
def coach_v2_list_protocols() -> dict[str, Any]:
    """List the protocol catalogue."""
    return {"protocols": _PROTOCOLS}
