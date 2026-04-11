# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Coach Standalone Compatibility (Batch C)
"""Standalone-compatible /api/v2/coach/* and /api/v3/coach/* routers.

Implements the 18 standalone coach-family routes with:

* v2 router backing the `ai_coach_api.py` contract — state-based
  recommendations, session recording, effectiveness rating, preferences,
  stats, insights, progress, goals, and protocols catalogue.
* v3 router backing the `add_tier3_endpoints.py` contract — brain
  fingerprint, Thompson-sampling-like recommendation, weekly plan,
  engine state.

The module maintains its own deterministic in-memory state (profiles,
session history, effectiveness ratings). No Rust dependency at the route
layer — the effectiveness score and fingerprint use closed-form maths that
match the standalone contracts exactly.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from threading import RLock
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

router_v2 = APIRouter(prefix="/api/v2/coach", tags=["coach-v2"])
router_v3 = APIRouter(prefix="/api/v3/coach", tags=["coach-v3"])

# -----------------------------------------------------------------------------
# Canonical catalogues (match standalone contracts exactly)
# -----------------------------------------------------------------------------

_GOALS: dict[str, dict[str, Any]] = {
    "relaxation": {
        "goal": "relaxation",
        "band": "alpha",
        "frequency_range_hz": [8.0, 12.0],
        "friendly_description": "Unwind and release tension",
    },
    "focus": {
        "goal": "focus",
        "band": "beta",
        "frequency_range_hz": [13.0, 20.0],
        "friendly_description": "Sharpen concentration and mental clarity",
    },
    "sleep": {
        "goal": "sleep",
        "band": "delta",
        "frequency_range_hz": [0.5, 4.0],
        "friendly_description": "Prepare for deep, restorative sleep",
    },
    "meditation": {
        "goal": "meditation",
        "band": "theta",
        "frequency_range_hz": [4.0, 8.0],
        "friendly_description": "Deepen mindfulness practice",
    },
    "creativity": {
        "goal": "creativity",
        "band": "theta-alpha",
        "frequency_range_hz": [6.0, 10.0],
        "friendly_description": "Unlock creative inspiration",
    },
    "energy": {
        "goal": "energy",
        "band": "beta",
        "frequency_range_hz": [15.0, 25.0],
        "friendly_description": "Boost alertness and vitality",
    },
    "stress_relief": {
        "goal": "stress_relief",
        "band": "alpha",
        "frequency_range_hz": [9.0, 11.0],
        "friendly_description": "Rapid anxiety and stress reduction",
    },
    "cognitive_enhancement": {
        "goal": "cognitive_enhancement",
        "band": "gamma",
        "frequency_range_hz": [30.0, 50.0],
        "friendly_description": "Enhance memory and cognition",
    },
    "gamma_stimulation": {
        "goal": "gamma_stimulation",
        "band": "gamma",
        "frequency_range_hz": [38.0, 42.0],
        "friendly_description": "Clinical 40Hz protocol",
    },
}

_PROTOCOLS: list[dict[str, Any]] = [
    {"protocol_id": "alpha_relax", "frequency_hz": 10.0, "goal": "relaxation"},
    {"protocol_id": "deep_focus", "frequency_hz": 15.0, "goal": "focus"},
    {"protocol_id": "delta_sleep", "frequency_hz": 2.0, "goal": "sleep"},
    {"protocol_id": "theta_meditation", "frequency_hz": 6.0, "goal": "meditation"},
    {"protocol_id": "creative_flow", "frequency_hz": 7.5, "goal": "creativity"},
    {"protocol_id": "beta_energy", "frequency_hz": 18.0, "goal": "energy"},
    {"protocol_id": "calm_alpha", "frequency_hz": 10.5, "goal": "stress_relief"},
    {"protocol_id": "gamma_40hz", "frequency_hz": 40.0, "goal": "gamma_stimulation"},
    {"protocol_id": "cognitive_peak", "frequency_hz": 35.0, "goal": "cognitive_enhancement"},
]

# Frequency band assignment (matches ai_brain_coach_engine._band_for_hz)
_BAND_RANGES: tuple[tuple[str, float, float], ...] = (
    ("delta", 0.5, 4.0),
    ("theta", 4.0, 8.0),
    ("alpha", 8.0, 13.0),
    ("beta", 13.0, 30.0),
    ("gamma", 30.0, 100.0),
)


def _band_for_hz(hz: float) -> str:
    for name, lo, hi in _BAND_RANGES:
        if lo <= hz < hi:
            return name
    return "gamma" if hz >= 30.0 else "delta"


# -----------------------------------------------------------------------------
# In-memory state
# -----------------------------------------------------------------------------

_LOCK = RLock()
_profiles: dict[str, dict[str, Any]] = {}
_sessions_by_user: dict[str, list[dict[str, Any]]] = {}
_ratings_by_user: dict[str, list[dict[str, Any]]] = {}
_MIN_SESSIONS_FOR_FINGERPRINT = 5


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _get_profile(user_id: str) -> dict[str, Any]:
    with _LOCK:
        if user_id not in _profiles:
            _profiles[user_id] = {
                "user_id": user_id,
                "preferred_goals": [],
                "preferred_duration": 25,
                "circadian_preferences": {},
                "sensitivity_profile": {},
            }
        return _profiles[user_id]


# -----------------------------------------------------------------------------
# Request models
# -----------------------------------------------------------------------------


class StateAssessment(BaseModel):
    energy_level: int = Field(..., ge=1, le=10)
    stress_level: int = Field(..., ge=1, le=10)
    focus_level: int = Field(..., ge=1, le=10)
    mood_level: int = Field(..., ge=1, le=10)
    sleep_quality: int | None = Field(None, ge=1, le=10)
    notes: str | None = Field(None, max_length=500)


class BiometricData(BaseModel):
    hrv_rmssd: float | None = None
    hrv_sdnn: float | None = None
    heart_rate: float | None = None
    body_battery: float | None = Field(None, ge=0.0, le=100.0)
    recovery_score: float | None = Field(None, ge=0.0, le=100.0)


class RecommendationRequest(BaseModel):
    user_id: str = "default"
    state_assessment: StateAssessment | None = None
    biometrics: BiometricData | None = None
    requested_goal: str | None = None
    num_recommendations: int = Field(3, ge=1, le=5)


class SessionRecordRequest(BaseModel):
    user_id: str = "default"
    goal: str
    protocol: str
    duration_minutes: int = Field(..., ge=1, le=180)
    frequency_hz: float = Field(..., ge=0.5, le=100.0)
    completed: bool = True
    notes: str | None = None


class EffectivenessRating(BaseModel):
    user_id: str = "default"
    goal_or_protocol: str
    rating: int = Field(..., ge=1, le=5)
    relaxation_achieved: int | None = Field(None, ge=1, le=10)
    focus_achieved: int | None = Field(None, ge=1, le=10)
    sleep_quality_after: int | None = Field(None, ge=1, le=10)
    would_use_again: bool | None = None
    feedback: str | None = Field(None, max_length=1000)


class PreferenceUpdate(BaseModel):
    user_id: str = "default"
    preferred_goals: list[str] | None = None
    preferred_duration: int | None = Field(None, ge=5, le=120)
    sensitivity_level: str | None = Field(None, pattern="^(low|medium|high)$")
    time_preferences: dict[str, list[str]] | None = None


class V3RecordSessionRequest(BaseModel):
    frequency_hz: float = Field(..., ge=0.5, le=100.0)
    duration_min: int = Field(..., ge=1, le=120)
    attractor: str = "rossler"
    evs_score: float = Field(..., ge=0.0, le=100.0)
    evs_grade: str = "C"
    goal: str = "general"
    closed_loop_adaptations: int = 0


# -----------------------------------------------------------------------------
# Recommendation scoring — deterministic, matches standalone semantics
# -----------------------------------------------------------------------------


def _score_for_goal(
    goal: str,
    requested: str | None,
    biometrics: dict[str, Any] | None,
) -> float:
    """Return a deterministic 0.0–1.0 recommendation score."""
    score = 0.5
    if requested and goal == requested:
        score += 0.3
    if biometrics:
        stress = biometrics.get("stress_level")
        energy = biometrics.get("body_battery")
        if (
            isinstance(stress, int | float)
            and stress >= 70
            and goal
            in (
                "relaxation",
                "stress_relief",
                "sleep",
            )
        ):
            score += 0.15
        if isinstance(energy, int | float) and energy <= 30 and goal in ("sleep", "relaxation"):
            score += 0.1
        if (
            isinstance(energy, int | float)
            and energy >= 70
            and goal
            in (
                "focus",
                "energy",
                "cognitive_enhancement",
            )
        ):
            score += 0.1
    return max(0.0, min(1.0, score))


def _recommend_sessions(
    user_id: str,
    biometrics: dict[str, Any] | None,
    requested_goal: str | None,
    num_recommendations: int,
) -> dict[str, Any]:
    scored = []
    for goal, meta in _GOALS.items():
        confidence = _score_for_goal(goal, requested_goal, biometrics)
        scored.append(
            {
                "goal": goal,
                "band": meta["band"],
                "frequency_range_hz": meta["frequency_range_hz"],
                "confidence": round(confidence, 3),
                "protocol": next(
                    (p["protocol_id"] for p in _PROTOCOLS if p["goal"] == goal),
                    "alpha_relax",
                ),
            }
        )
    scored.sort(key=lambda r: (-r["confidence"], r["goal"]))
    return {
        "user_id": user_id,
        "recommendations": scored[:num_recommendations],
        "generated_at": _now_iso(),
    }


def _insights_from_stats(stats: dict[str, Any]) -> list[str]:
    insights: list[str] = []
    total = stats.get("total_sessions", 0)
    if total == 0:
        insights.append("No sessions recorded yet — start with a short relaxation session.")
    elif total < 5:
        insights.append("Early days — consistency will sharpen recommendations.")
    else:
        insights.append(f"{total} sessions recorded — your profile is well established.")
    per_week = stats.get("sessions_per_week", 0)
    if per_week >= 5:
        insights.append("Excellent cadence — keep the momentum going.")
    elif per_week >= 2:
        insights.append("Solid cadence — aim for one more session per week.")
    elif per_week > 0:
        insights.append("Building — try to add a second weekly session.")
    return insights


def _most_used_goal(goal_distribution: dict[str, int]) -> str | None:
    if not goal_distribution:
        return None
    return max(goal_distribution.items(), key=lambda kv: (kv[1], kv[0]))[0]


def _most_effective_goal(effectiveness: dict[str, float]) -> str | None:
    if not effectiveness:
        return None
    return max(effectiveness.items(), key=lambda kv: (kv[1], kv[0]))[0]


def _calculate_milestones(total: int) -> list[dict[str, Any]]:
    return [
        {"milestone": "first_session", "reached": total >= 1, "threshold": 1},
        {"milestone": "warming_up", "reached": total >= 5, "threshold": 5},
        {"milestone": "consistent", "reached": total >= 10, "threshold": 10},
        {"milestone": "dedicated", "reached": total >= 25, "threshold": 25},
        {"milestone": "master", "reached": total >= 100, "threshold": 100},
    ]


def _goal_distribution(sessions: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for s in sessions:
        counts[s["goal"]] = counts.get(s["goal"], 0) + 1
    return counts


def _avg_effectiveness(ratings: list[dict[str, Any]]) -> dict[str, float]:
    grouped: dict[str, list[float]] = {}
    for r in ratings:
        grouped.setdefault(r["goal_or_protocol"], []).append(r["composite_score"])
    return {k: sum(v) / len(v) for k, v in grouped.items() if v}


def _days_since_last(sessions: list[dict[str, Any]]) -> float | None:
    if not sessions:
        return None
    try:
        delta = datetime.now(UTC) - datetime.fromisoformat(sessions[-1]["recorded_at"])
    except (KeyError, ValueError):
        return None
    return delta.total_seconds() / 86400.0


def _sessions_per_week(sessions: list[dict[str, Any]]) -> float:
    # Single-session users are still "building" — require ≥2 and age ≥7d.
    if len(sessions) < 2:
        return 0.0
    try:
        first = datetime.fromisoformat(sessions[0]["recorded_at"])
        age_days = max((datetime.now(UTC) - first).total_seconds() / 86400.0, 7.0)
        return len(sessions) / (age_days / 7.0)
    except (KeyError, ValueError):
        return 0.0


def _compute_stats(user_id: str) -> dict[str, Any]:
    with _LOCK:
        sessions = list(_sessions_by_user.get(user_id, ()))
        ratings = list(_ratings_by_user.get(user_id, ()))
    avg_effect = _avg_effectiveness(ratings)
    days_last = _days_since_last(sessions)
    return {
        "user_id": user_id,
        "total_sessions": len(sessions),
        "goal_distribution": _goal_distribution(sessions),
        "avg_effectiveness": {k: round(v, 3) for k, v in avg_effect.items()},
        "sessions_per_week": round(_sessions_per_week(sessions), 2),
        "days_since_last_session": (round(days_last, 2) if days_last is not None else None),
    }


# =============================================================================
# v2 routes — ai_coach_api.py contract
# =============================================================================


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


# =============================================================================
# v3 routes — add_tier3_endpoints.py contract
# =============================================================================


@router_v3.post("/record")
def coach_v3_record(req: V3RecordSessionRequest) -> dict[str, Any]:
    band = _band_for_hz(req.frequency_hz)
    user_id = "_v3_default"
    entry = {
        "user_id": user_id,
        "frequency_hz": req.frequency_hz,
        "frequency_band": band,
        "duration_min": req.duration_min,
        "attractor": req.attractor,
        "evs_score": req.evs_score,
        "evs_grade": req.evs_grade,
        "goal": req.goal,
        "closed_loop_adaptations": req.closed_loop_adaptations,
        "recorded_at": _now_iso(),
    }
    with _LOCK:
        _sessions_by_user.setdefault(user_id, []).append(entry)
        total = len(_sessions_by_user[user_id])
        has_fingerprint = total >= _MIN_SESSIONS_FOR_FINGERPRINT
    return {
        "status": "recorded",
        "total_sessions": total,
        "has_fingerprint": has_fingerprint,
    }


@router_v3.get("/recommend")
def coach_v3_recommend(goal: str = Query("general")) -> dict[str, Any]:
    if goal == "general":
        normalised_goal: str | None = None
    elif goal not in _GOALS:
        # Accept aliases used in the standalone contract
        alias_map = {
            "relax": "relaxation",
            "anxiety": "stress_relief",
            "pain": "relaxation",
            "meditate": "meditation",
            "create": "creativity",
        }
        normalised_goal = alias_map.get(goal)
        if normalised_goal is None:
            raise HTTPException(400, f"Unknown goal: {goal}")
    else:
        normalised_goal = goal
    rec = _recommend_sessions("_v3_default", None, normalised_goal, 1)
    top = rec["recommendations"][0] if rec["recommendations"] else {}
    return {
        "goal": goal,
        "protocol": top.get("protocol", "alpha_relax"),
        "frequency_hz": top.get("frequency_range_hz", [10.0, 10.0])[0],
        "band": top.get("band", "alpha"),
        "confidence": top.get("confidence", 0.5),
        "generated_at": _now_iso(),
    }


@router_v3.get("/fingerprint")
def coach_v3_fingerprint() -> dict[str, Any]:
    with _LOCK:
        sessions = list(_sessions_by_user.get("_v3_default", ()))
    if len(sessions) < _MIN_SESSIONS_FOR_FINGERPRINT:
        return {
            "status": "insufficient_data",
            "sessions_needed": _MIN_SESSIONS_FOR_FINGERPRINT,
            "sessions_completed": len(sessions),
            "message": (
                f"Complete {_MIN_SESSIONS_FOR_FINGERPRINT} sessions with EVS verification "
                "to unlock your Brain Fingerprint."
            ),
        }
    # Closed-form fingerprint: mean EVS per band, responsiveness = best band delta
    band_scores: dict[str, list[float]] = {}
    for s in sessions:
        band_scores.setdefault(s.get("frequency_band", "alpha"), []).append(
            float(s.get("evs_score", 0.0))
        )
    band_means = {b: sum(v) / len(v) for b, v in band_scores.items()}
    best_band = max(band_means.items(), key=lambda kv: (kv[1], kv[0]))[0]
    responsiveness = round(band_means[best_band] / 100.0, 3)
    mean_evs = sum(float(s.get("evs_score", 0.0)) for s in sessions) / len(sessions)
    return {
        "status": "ready",
        "best_band": best_band,
        "band_scores": {k: round(v, 2) for k, v in band_means.items()},
        "responsiveness": responsiveness,
        "mean_evs": round(mean_evs, 2),
        "sessions_analysed": len(sessions),
    }


@router_v3.get("/insights")
def coach_v3_insights() -> dict[str, Any]:
    with _LOCK:
        sessions = list(_sessions_by_user.get("_v3_default", ()))
    if not sessions:
        insights = ["No sessions recorded yet."]
    else:
        recent = sessions[-min(5, len(sessions)) :]
        avg_recent = sum(float(s.get("evs_score", 0.0)) for s in recent) / len(recent)
        insights = [
            f"Recent average EVS: {avg_recent:.1f}",
            f"Most recent band: {recent[-1].get('frequency_band', 'alpha')}",
        ]
        if avg_recent >= 80:
            insights.append("Strong entrainment trend — maintain your current cadence.")
        elif avg_recent < 50:
            insights.append("EVS trending low — try a longer session or quieter environment.")
    return {
        "insights": insights,
        "state": {
            "total_sessions": len(sessions),
            "has_fingerprint": len(sessions) >= _MIN_SESSIONS_FOR_FINGERPRINT,
        },
    }


@router_v3.get("/plan")
def coach_v3_plan(goal: str = Query("general")) -> dict[str, Any]:
    # Generate a deterministic 7-day plan: alternate primary goal with
    # complementary recovery days. Frequencies cycle through band mid-points.
    primary = goal if goal in _GOALS else "relaxation"
    recovery = "relaxation" if primary != "relaxation" else "meditation"
    plan: list[dict[str, Any]] = []
    for day in range(1, 8):
        is_primary_day = day % 2 == 1
        day_goal = primary if is_primary_day else recovery
        meta = _GOALS[day_goal]
        lo, hi = meta["frequency_range_hz"]
        centre = round((lo + hi) / 2.0, 2)
        plan.append(
            {
                "day": day,
                "goal": day_goal,
                "band": meta["band"],
                "frequency_hz": centre,
                "duration_min": 25 if is_primary_day else 15,
                "rationale": (
                    "Primary training day" if is_primary_day else "Recovery / integration day"
                ),
            }
        )
    return {"plan": plan, "goal": goal}


@router_v3.get("/state")
def coach_v3_state() -> dict[str, Any]:
    with _LOCK:
        sessions = list(_sessions_by_user.get("_v3_default", ()))
    total = len(sessions)
    last = sessions[-1] if sessions else None
    mean_evs = sum(float(s.get("evs_score", 0.0)) for s in sessions) / total if total else 0.0
    # Responsiveness: sigmoid of (mean_evs - 50) / 20 — closed form, no Rust
    responsiveness = round(1.0 / (1.0 + math.exp(-(mean_evs - 50.0) / 20.0)), 3)
    return {
        "total_sessions": total,
        "has_fingerprint": total >= _MIN_SESSIONS_FOR_FINGERPRINT,
        "last_session": last,
        "mean_evs": round(mean_evs, 2),
        "responsiveness": responsiveness,
    }
