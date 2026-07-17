# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — AI Protocol Optimization Standalone Compatibility (Batch C)
"""Standalone-compatible /api/v3/ai/* routes.

Ports the 13 routes exposed by `add_phase17_endpoints.py` in the CCW
standalone application. The compat layer keeps deterministic in-memory
state for optimisation sessions, user profiles, and simulated Q-learning
statistics. All scoring is closed-form — no sklearn or reinforcement-
learning dependency at the route layer.

Optimisation sessions (`_sessions`, keyed by a server-generated session id)
and profiles (`_profiles`, keyed by the account id) are per-account.
`start_session` stamps the caller as owner, and every route that reads,
mutates, or ends a session by id (`/session/update`, `/session/end`,
`/session/{id}/status`) resolves it through `_owned_session`, so one account
can neither read, adjust, nor terminate another's session; a foreign session
id folds into the same 404 (or inactive status) a missing one returns. The
`profile/{id}` routes ignore the path id and read the caller's own profile.
`/analytics/model-stats` deliberately returns fleet-wide aggregate counts
only (no per-account rows) — an operator-surface metric, not per-user data.
"""

from __future__ import annotations

import math
import time
import uuid
from enum import StrEnum
from threading import RLock
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id

router = APIRouter(prefix="/api/v3/ai", tags=["ai-v3"])


class OptimizationGoal(StrEnum):
    FOCUS = "focus"
    RELAXATION = "relaxation"
    MEDITATION = "meditation"
    SLEEP = "sleep"
    CREATIVITY = "creativity"
    ENERGY = "energy"
    COHERENCE = "coherence"
    CUSTOM = "custom"


_GOAL_DESCRIPTIONS: dict[OptimizationGoal, str] = {
    OptimizationGoal.FOCUS: (
        "Enhance concentration and mental clarity using beta wave entrainment"
    ),
    OptimizationGoal.RELAXATION: "Reduce stress and promote calm using alpha wave protocols",
    OptimizationGoal.MEDITATION: "Deepen meditative states with theta wave entrainment",
    OptimizationGoal.SLEEP: "Facilitate sleep onset with delta wave protocols",
    OptimizationGoal.CREATIVITY: "Enhance creative thinking at the alpha-theta border",
    OptimizationGoal.ENERGY: "Boost alertness and energy with high beta/gamma protocols",
    OptimizationGoal.COHERENCE: "Optimize heart-brain coherence at 0.10 Hz",
    OptimizationGoal.CUSTOM: "Custom optimization based on user-defined targets",
}

_DEFAULT_PROTOCOLS: dict[OptimizationGoal, dict[str, float]] = {
    OptimizationGoal.FOCUS: {
        "beat_frequency": 15.0,
        "volume": 0.75,
        "visual_intensity": 0.6,
        "haptic_intensity": 0.5,
        "modulation_depth": 0.7,
    },
    OptimizationGoal.RELAXATION: {
        "beat_frequency": 10.0,
        "volume": 0.6,
        "visual_intensity": 0.4,
        "haptic_intensity": 0.3,
        "modulation_depth": 0.8,
    },
    OptimizationGoal.MEDITATION: {
        "beat_frequency": 6.0,
        "volume": 0.55,
        "visual_intensity": 0.3,
        "haptic_intensity": 0.2,
        "modulation_depth": 0.9,
    },
    OptimizationGoal.SLEEP: {
        "beat_frequency": 2.0,
        "volume": 0.45,
        "visual_intensity": 0.15,
        "haptic_intensity": 0.1,
        "modulation_depth": 0.95,
    },
    OptimizationGoal.CREATIVITY: {
        "beat_frequency": 7.5,
        "volume": 0.65,
        "visual_intensity": 0.5,
        "haptic_intensity": 0.35,
        "modulation_depth": 0.75,
    },
    OptimizationGoal.ENERGY: {
        "beat_frequency": 20.0,
        "volume": 0.85,
        "visual_intensity": 0.75,
        "haptic_intensity": 0.6,
        "modulation_depth": 0.6,
    },
    OptimizationGoal.COHERENCE: {
        "beat_frequency": 0.1,
        "volume": 0.55,
        "visual_intensity": 0.4,
        "haptic_intensity": 0.3,
        "modulation_depth": 0.85,
    },
    OptimizationGoal.CUSTOM: {
        "beat_frequency": 10.0,
        "volume": 0.65,
        "visual_intensity": 0.5,
        "haptic_intensity": 0.4,
        "modulation_depth": 0.7,
    },
}


class BiometricInput(BaseModel):
    eeg_alpha: float = Field(0.0, ge=0.0, le=100.0)
    eeg_beta: float = Field(0.0, ge=0.0, le=100.0)
    eeg_theta: float = Field(0.0, ge=0.0, le=100.0)
    eeg_gamma: float = Field(0.0, ge=0.0, le=100.0)
    eeg_delta: float = Field(0.0, ge=0.0, le=100.0)
    focus_score: float = Field(0.0, ge=0.0, le=100.0)
    relaxation_score: float = Field(0.0, ge=0.0, le=100.0)
    meditation_score: float = Field(0.0, ge=0.0, le=100.0)
    heart_rate: float = Field(70.0, ge=30.0, le=220.0)
    hrv_rmssd: float = Field(40.0, ge=0.0, le=200.0)
    hrv_coherence: float = Field(50.0, ge=0.0, le=100.0)
    stress_index: float = Field(50.0, ge=0.0, le=200.0)


class SessionStartRequest(BaseModel):
    goal: str = Field(...)
    initial_biometrics: BiometricInput | None = None
    initial_protocol: dict[str, Any] | None = None


class SessionUpdateRequest(BaseModel):
    session_id: str = Field(..., min_length=1)
    current_biometrics: BiometricInput


class SessionEndRequest(BaseModel):
    session_id: str = Field(..., min_length=1)
    final_biometrics: BiometricInput
    user_rating: float | None = Field(None, ge=1.0, le=5.0)


class RecommendationRequest(BaseModel):
    goal: str = Field(...)


class PredictionRequest(BaseModel):
    goal: str = Field(...)
    current_biometrics: BiometricInput | None = None


class ProtocolOptimizeRequest(BaseModel):
    goal: str
    current_protocol: dict[str, Any]
    current_biometrics: BiometricInput


_LOCK = RLock()
_sessions: dict[str, dict[str, Any]] = {}
_profiles: dict[str, dict[str, Any]] = {}


def _parse_goal(goal_str: str) -> OptimizationGoal:
    try:
        return OptimizationGoal(goal_str.lower())
    except ValueError as exc:
        valid = [g.value for g in OptimizationGoal]
        raise HTTPException(400, f"Invalid goal: {goal_str}. Valid goals: {valid}") from exc


def _ensure_profile(user_id: str) -> dict[str, Any]:
    with _LOCK:
        if user_id not in _profiles:
            _profiles[user_id] = {
                "user_id": user_id,
                "session_count": 0,
                "ratings": [],
                "goal_history": {},
                "last_session_at": None,
            }
        return _profiles[user_id]


def _owned_session(session_id: str, user_id: str) -> dict[str, Any]:
    """Resolve a session the caller owns, else 404.

    A session belonging to another account folds into the same 404 a missing
    session returns, so an id cannot be probed for existence across accounts.
    """
    with _LOCK:
        session = _sessions.get(session_id)
    if session is None or session["user_id"] != user_id:
        raise HTTPException(404, "Session not found")
    return session


def _achievement_score(bio: BiometricInput, goal: OptimizationGoal) -> float:
    """Closed-form 0..100 achievement from biometrics."""
    if goal == OptimizationGoal.FOCUS:
        return min(100.0, (bio.focus_score + bio.eeg_beta + bio.eeg_gamma) / 3.0)
    if goal == OptimizationGoal.RELAXATION:
        return min(100.0, (bio.relaxation_score + bio.eeg_alpha + bio.hrv_coherence) / 3.0)
    if goal == OptimizationGoal.MEDITATION:
        return min(100.0, (bio.meditation_score + bio.eeg_theta) / 2.0)
    if goal == OptimizationGoal.SLEEP:
        return min(100.0, (bio.eeg_delta + bio.relaxation_score) / 2.0)
    if goal == OptimizationGoal.CREATIVITY:
        return min(100.0, (bio.eeg_alpha + bio.eeg_theta) / 2.0)
    if goal == OptimizationGoal.ENERGY:
        return min(100.0, (bio.eeg_beta + bio.eeg_gamma + bio.focus_score) / 3.0)
    if goal == OptimizationGoal.COHERENCE:
        return min(100.0, bio.hrv_coherence)
    # CUSTOM: balanced weighting
    return min(100.0, (bio.focus_score + bio.relaxation_score + bio.hrv_coherence) / 3.0)


def _default_protocol(goal: OptimizationGoal) -> dict[str, float]:
    return dict(_DEFAULT_PROTOCOLS[goal])


def _protocol_number(
    protocol: dict[str, Any], key: str, default: float, *, label: str = "current_protocol"
) -> float:
    """Read a numeric protocol value, answering 400 on a non-numeric client value.

    ``current_protocol``/``initial_protocol`` are ``dict[str, Any]`` so their
    values are not coerced by Pydantic; a non-numeric value on a real protocol
    key used to reach ``float(...)`` unguarded and surface as a 500, and
    ``float()`` accepts JSON ``NaN``/``Infinity`` without raising, so a
    non-finite value used to sail through the except guard into the stored
    protocol. A missing key falls back to ``default``; a numeric string is
    still accepted.
    """
    if key not in protocol:
        return default
    try:
        result = float(protocol[key])
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, f"{label}[{key!r}] must be numeric") from exc
    if not math.isfinite(result):
        raise HTTPException(400, f"{label}[{key!r}] must be finite")
    return result


def _optimise_protocol(
    goal: OptimizationGoal, current: dict[str, Any], bio: BiometricInput
) -> dict[str, float]:
    """Adjust protocol towards default target, biased by current achievement."""
    target = _default_protocol(goal)
    achievement = _achievement_score(bio, goal) / 100.0
    # If achievement is already high, stay closer to current; else move towards target.
    alpha = 0.3 + (1.0 - achievement) * 0.5  # 0.3..0.8
    optimised: dict[str, float] = {}
    for key, default_value in target.items():
        current_value = _protocol_number(current, key, default_value)
        optimised[key] = round(current_value * (1.0 - alpha) + default_value * alpha, 4)
    return optimised


def _describe_changes(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    changes: list[str] = []
    thresholds = {
        "beat_frequency": 0.5,
        "volume": 0.05,
        "visual_intensity": 0.05,
        "haptic_intensity": 0.05,
        "modulation_depth": 0.05,
    }
    for key, thresh in thresholds.items():
        # ``old`` is the client-supplied protocol; ``new`` is the server-built
        # optimised dict (always clean floats), so only ``old`` needs guarding.
        old_v = _protocol_number(old, key, 0.0)
        new_v = float(new.get(key, 0.0))
        if abs(new_v - old_v) > thresh:
            if key == "beat_frequency":
                changes.append(f"Beat frequency: {old_v:.1f} -> {new_v:.1f} Hz")
            else:
                changes.append(f"{key.replace('_', ' ').title()}: {old_v:.0%} -> {new_v:.0%}")
    return changes if changes else ["No significant changes recommended"]


# -----------------------------------------------------------------------------
# Routes
# -----------------------------------------------------------------------------


@router.post("/session/start")
def start_session(
    request: SessionStartRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    goal = _parse_goal(request.goal)
    session_id = uuid.uuid4().hex[:16]
    protocol = _default_protocol(goal)
    if request.initial_protocol:
        for key in request.initial_protocol:
            if key in protocol:
                protocol[key] = _protocol_number(
                    request.initial_protocol, key, protocol[key], label="initial_protocol"
                )
    bio = request.initial_biometrics or BiometricInput.model_construct()
    _ensure_profile(user_id)
    entry = {
        "session_id": session_id,
        "user_id": user_id,
        "goal": goal.value,
        "start_time": time.time(),
        "protocol_history": [dict(protocol)],
        "last_biometrics": bio.model_dump(),
        "adjustments": 0,
    }
    with _LOCK:
        _sessions[session_id] = entry
    return {
        "session_id": session_id,
        "user_id": user_id,
        "goal": goal.value,
        "initial_protocol": protocol,
        "initial_achievement": round(_achievement_score(bio, goal), 2),
    }


@router.post("/session/update")
def update_session(
    request: SessionUpdateRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    with _LOCK:
        session = _owned_session(request.session_id, user_id)
        current_protocol = session["protocol_history"][-1]
        goal = OptimizationGoal(session["goal"])
        optimised = _optimise_protocol(goal, current_protocol, request.current_biometrics)
        session["protocol_history"].append(optimised)
        session["last_biometrics"] = request.current_biometrics.model_dump()
        session["adjustments"] += 1
    achievement = _achievement_score(request.current_biometrics, goal)
    return {
        "session_id": request.session_id,
        "adjusted_protocol": optimised,
        "changes": _describe_changes(current_protocol, optimised),
        "achievement": round(achievement, 2),
        "adjustments": session["adjustments"],
    }


@router.post("/session/end")
def end_session(
    request: SessionEndRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    with _LOCK:
        session = _owned_session(request.session_id, user_id)
        _sessions.pop(request.session_id, None)
    goal = OptimizationGoal(session["goal"])
    achievement = _achievement_score(request.final_biometrics, goal)
    duration_seconds = time.time() - session["start_time"]
    profile = _ensure_profile(session["user_id"])
    with _LOCK:
        profile["session_count"] += 1
        profile["last_session_at"] = time.time()
        profile["goal_history"].setdefault(goal.value, []).append(round(achievement, 2))
        if request.user_rating is not None:
            profile["ratings"].append(float(request.user_rating))
    return {
        "session_id": request.session_id,
        "goal": goal.value,
        "duration_seconds": round(duration_seconds, 2),
        "final_achievement": round(achievement, 2),
        "user_rating": request.user_rating,
        "adjustments": session["adjustments"],
    }


@router.get("/session/{session_id}/status")
def session_status(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    with _LOCK:
        session = _sessions.get(session_id)
    # A foreign session is indistinguishable from a missing one — both inactive,
    # so status cannot be used to probe another account's session existence.
    if session is None or session["user_id"] != user_id:
        return {"session_id": session_id, "active": False}
    return {
        "session_id": session_id,
        "active": True,
        "goal": session["goal"],
        "user_id": session["user_id"],
        "elapsed_seconds": round(time.time() - session["start_time"], 2),
        "protocol_adjustments": len(session["protocol_history"]) - 1,
    }


@router.post("/recommendations")
def recommendations(
    request: RecommendationRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    goal = _parse_goal(request.goal)
    profile = _ensure_profile(user_id)
    history = profile["goal_history"].get(goal.value, [])
    avg_achievement = sum(history) / len(history) if history else 50.0
    return {
        "user_id": user_id,
        "goal": goal.value,
        "recommended_protocol": _default_protocol(goal),
        "expected_achievement": round(avg_achievement, 2),
        "session_count_for_goal": len(history),
        "description": _GOAL_DESCRIPTIONS[goal],
    }


@router.get("/goals")
def list_goals() -> dict[str, Any]:
    return {
        "goals": [
            {
                "value": goal.value,
                "name": goal.value.title(),
                "description": _GOAL_DESCRIPTIONS[goal],
            }
            for goal in OptimizationGoal
        ]
    }


@router.post("/predict/outcome")
def predict_outcome(
    request: PredictionRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    goal = _parse_goal(request.goal)
    bio = request.current_biometrics or BiometricInput.model_construct()
    baseline = _achievement_score(bio, goal)
    profile = _ensure_profile(user_id)
    history = profile["goal_history"].get(goal.value, [])
    learning_boost = min(20.0, len(history) * 2.0)
    predicted = min(100.0, baseline + learning_boost)
    # Optimal duration based on goal: sigmoid-blended 15..45 min
    optimal = 15.0 + (1.0 - math.exp(-len(history) / 5.0)) * 30.0
    return {
        "user_id": user_id,
        "goal": goal.value,
        "predicted_achievement": round(predicted, 2),
        "predicted_duration_optimal": round(optimal, 1),
        "predicted_duration_minimum": round(optimal * 0.5, 1),
        "confidence": round(min(1.0, 0.4 + len(history) * 0.05), 3),
        "factors": {
            "baseline_from_biometrics": round(baseline, 2),
            "learning_boost": round(learning_boost, 2),
            "history_length": len(history),
        },
        "recommendations": [
            f"Aim for {round(optimal, 1)} minutes" if len(history) > 0 else "Start with 20 minutes",
        ],
    }


@router.get("/predict/timing/{path_user_id}/{goal}")
def predict_timing(
    path_user_id: str,
    goal: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    del path_user_id
    parsed_goal = _parse_goal(goal)
    profile = _ensure_profile(user_id)
    history = profile["goal_history"].get(parsed_goal.value, [])
    # Deterministic optimal hours by goal
    optimal_hours_map: dict[OptimizationGoal, list[int]] = {
        OptimizationGoal.FOCUS: [9, 10, 11, 14],
        OptimizationGoal.RELAXATION: [18, 19, 20, 21],
        OptimizationGoal.MEDITATION: [6, 7, 21, 22],
        OptimizationGoal.SLEEP: [21, 22, 23],
        OptimizationGoal.CREATIVITY: [10, 11, 15, 16],
        OptimizationGoal.ENERGY: [7, 8, 13],
        OptimizationGoal.COHERENCE: [8, 9, 17, 18],
        OptimizationGoal.CUSTOM: [9, 14, 20],
    }
    avoid_hours_map: dict[OptimizationGoal, list[int]] = {
        OptimizationGoal.FOCUS: [0, 1, 2, 3, 22, 23],
        OptimizationGoal.SLEEP: list(range(6, 18)),
        OptimizationGoal.ENERGY: [21, 22, 23, 0, 1],
        OptimizationGoal.COHERENCE: [2, 3, 4, 5],
    }
    return {
        "user_id": user_id,
        "goal": parsed_goal.value,
        "optimal_hours": optimal_hours_map[parsed_goal],
        "optimal_days": ["monday", "tuesday", "wednesday", "thursday", "friday"],
        "avoid_hours": avoid_hours_map.get(parsed_goal, []),
        "circadian_phase": "morning" if parsed_goal == OptimizationGoal.FOCUS else "evening",
        "confidence": round(min(1.0, 0.3 + len(history) * 0.05), 3),
    }


@router.get("/profile/{path_user_id}")
def get_profile(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    del path_user_id
    profile = _ensure_profile(user_id)
    avg_rating = sum(profile["ratings"]) / len(profile["ratings"]) if profile["ratings"] else None
    return {
        "user_id": user_id,
        "session_count": profile["session_count"],
        "goal_history": profile["goal_history"],
        "average_rating": round(avg_rating, 2) if avg_rating is not None else None,
        "last_session_at": profile["last_session_at"],
    }


@router.get("/profile/{path_user_id}/detailed")
def get_detailed_profile(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    del path_user_id
    profile = _ensure_profile(user_id)
    history = profile["goal_history"]

    def _avg(values: list[float]) -> float:
        return round(sum(values) / len(values), 2) if values else 0.0

    alpha_score = _avg(history.get("relaxation", []))
    theta_score = _avg(history.get("meditation", []))
    beta_score = _avg(history.get("focus", []))
    gamma_score = _avg(history.get("energy", []))
    all_scores = [s for scores in history.values() for s in scores]
    return {
        "user_id": user_id,
        "responsiveness": {
            "alpha": alpha_score,
            "theta": theta_score,
            "beta": beta_score,
            "gamma": gamma_score,
        },
        "preferences": {
            "modalities": ["audio", "visual"],
            "intensity": 0.7,
            "session_length": 25,
        },
        "timing": {
            "peak_focus_hours": [9, 10, 11],
            "peak_relaxation_hours": [18, 19, 20],
        },
        "learning": {
            "adaptation_rate": round(min(1.0, profile["session_count"] * 0.05), 3),
            "plateau_threshold": 0.85,
        },
        "performance": {
            "average_achievement": _avg(all_scores),
            "best_achievement": round(max(all_scores), 2) if all_scores else 0.0,
            "consistency_score": round(
                1.0 - (max(all_scores) - min(all_scores)) / 100.0 if len(all_scores) > 1 else 0.0,
                3,
            ),
        },
    }


@router.get("/protocol/default/{goal}")
def get_default_protocol(goal: str) -> dict[str, Any]:
    parsed = _parse_goal(goal)
    return {"goal": parsed.value, "protocol": _default_protocol(parsed)}


@router.post("/protocol/optimize")
def optimise_protocol_route(request: ProtocolOptimizeRequest) -> dict[str, Any]:
    parsed = _parse_goal(request.goal)
    optimised = _optimise_protocol(parsed, request.current_protocol, request.current_biometrics)
    # Note: the "optimized_protocol" JSON key is intentionally American —
    # it mirrors the exact standalone contract at /protocol/optimize.
    return {
        "goal": parsed.value,
        "original_protocol": request.current_protocol,
        "optimized_protocol": optimised,
        "changes": _describe_changes(request.current_protocol, optimised),
    }


@router.get("/analytics/model-stats")
def model_stats() -> dict[str, Any]:
    with _LOCK:
        total_sessions = sum(p["session_count"] for p in _profiles.values())
        total_users = len(_profiles)
    # Simulated Q-learning stats per goal
    stats: dict[str, dict[str, Any]] = {}
    for goal in OptimizationGoal:
        goal_sessions = sum(len(p["goal_history"].get(goal.value, [])) for p in _profiles.values())
        stats[goal.value] = {
            "q_table_size": goal_sessions * 4,
            "exploration_rate": round(max(0.05, 0.3 - goal_sessions * 0.01), 3),
            "learning_rate": 0.1,
            "total_sessions": goal_sessions,
        }
    return {
        "total_users": total_users,
        "total_sessions": total_sessions,
        "per_goal": stats,
    }
