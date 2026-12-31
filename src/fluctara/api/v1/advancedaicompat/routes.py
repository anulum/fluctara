# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Advanced AI Compat: FastAPI Route Handlers
"""FastAPI route handlers for /api/v3/advanced-ai/* compat endpoints."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from fluctara.api.retention import RECORDS_PER_ACCOUNT, checked
from fluctara.api.v1.deps import get_current_user_id, require_operator, require_same_account
from fluctara.api.v1.privacy import require_biometric_choice

from . import state as _state
from .models import (
    AIModelProvider,
    APIKeyRequest,
    BirthDateRequest,
    ChatRequest,
    CoachingStyle,
    ProtocolGenerationRequest,
    RealTimeAdjustRequest,
    RecommendationRequest,
    ScheduleRecommendationRequest,
    SessionOutcomeRequest,
)
from .state import (
    _LOCK,
    _STYLE_DESCRIPTIONS,
    _STYLE_REPLIES,
    _SUGGESTIONS_BY_MOOD,
    _apply_hrv_adjustments,
    _apply_rampdown,
    _apply_stress_adjustments,
    _biorhythm_cycles,
    _birth_dates,
    _chat_history,
    _config,
    _critical_days,
    _detect_mood,
    _session_outcomes,
    _user_patterns,
)

#: Most chat entries (user and coach) kept per account.
MAX_CHAT_HISTORY = 200

router = APIRouter(prefix="/api/v3/advanced-ai", tags=["advanced-ai"])


# -----------------------------------------------------------------------------
# Biorhythm routes
# -----------------------------------------------------------------------------


@router.post("/biorhythm/set-birthdate")
def set_birth_date(
    request: BirthDateRequest, caller: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Store the caller's birth date for biorhythm cycles."""
    user_id = require_same_account(request.user_id, caller)
    try:
        parsed = datetime.fromisoformat(request.birth_date).date()
    except ValueError as exc:
        # Name the field, not the parser ("Invalid isoformat string: ...").
        raise HTTPException(
            400, "Invalid date format: birth_date must be an ISO date (YYYY-MM-DD)"
        ) from exc
    with _LOCK:
        _birth_dates[user_id] = parsed
    return {
        "status": "success",
        "message": "Birth date set successfully",
        "user_id": user_id,
    }


def _require_birth(user_id: str) -> Any:
    """Return the stored birth date, or 404 when the account has none."""
    with _LOCK:
        birth = _birth_dates.get(user_id)
    if birth is None:
        raise HTTPException(404, "Birth date not set. Use /biorhythm/set-birthdate first.")
    return birth


@router.get("/biorhythm/{user_id}")
def get_biorhythm(
    user_id: str,
    target_date: str | None = None,
    caller: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the caller's biorhythm cycles for a date (today by default)."""
    require_same_account(user_id, caller)
    birth = _require_birth(user_id)
    if target_date is not None:
        try:
            target = datetime.fromisoformat(target_date).date()
        except ValueError as exc:
            raise HTTPException(
                400, "Invalid date format: target_date must be an ISO date (YYYY-MM-DD)"
            ) from exc
    else:
        target = datetime.now(UTC).date()
    cycles = _biorhythm_cycles(birth, target)
    composite = sum(cycles.values()) / len(cycles)

    return {
        "user_id": user_id,
        "date": target.isoformat(),
        "cycles": {k: round(v, 3) for k, v in cycles.items()},
        "composite": round(composite, 3),
        "critical_days": _critical_days(cycles),
        "optimal_activities": _state._optimal_activities(cycles),
    }


@router.get("/biorhythm/{user_id}/forecast")
def get_biorhythm_forecast(
    user_id: str, days: int = 7, caller: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Return the caller's biorhythm cycles for the next ``days`` days (1–30)."""
    require_same_account(user_id, caller)
    if not 1 <= days <= 30:
        raise HTTPException(400, "Days must be between 1 and 30")
    birth = _require_birth(user_id)
    today = datetime.now(UTC).date()
    forecast: list[dict[str, Any]] = []
    for offset in range(days):
        target = today + timedelta(days=offset)
        cycles = _biorhythm_cycles(birth, target)
        composite = sum(cycles.values()) / len(cycles)
        forecast.append(
            {
                "date": target.isoformat(),
                "cycles": {k: round(v, 3) for k, v in cycles.items()},
                "composite": round(composite, 3),
                "critical_days": _critical_days(cycles),
                "optimal_activities": _state._optimal_activities(cycles),
            }
        )
    return {"user_id": user_id, "forecast_days": days, "forecast": forecast}


# -----------------------------------------------------------------------------
# Predictive recommendation routes
# -----------------------------------------------------------------------------


def _recommendation(
    user_id: str,
    bio: Any | None,
    preferred_goals: list[str] | None,
) -> dict[str, Any]:
    """Pick a goal from preferences or biometrics and score it from the account's outcomes."""
    goal = "relaxation"
    if preferred_goals:
        goal = preferred_goals[0]
    elif bio and bio.stress_index and bio.stress_index > 60:
        goal = "stress_relief"
    elif bio and bio.focus_score and bio.focus_score > 60:
        goal = "focus"
    with _LOCK:
        history = _session_outcomes.get(user_id, [])
    # Only the account's own recorded outcomes count; without them there is no figure
    # (a fixed 60.0 and a history-length "confidence" used to stand in for one).
    effectiveness = (
        round(sum(o["effectiveness"] for o in history) / len(history), 1) if history else None
    )
    now = datetime.now(UTC)
    return {
        "recommended_goal": goal,
        "recommended_protocol": f"{goal}_default",
        "optimal_time": now.isoformat(),
        "predicted_effectiveness": effectiveness,
        "confidence": None,
        "reasoning": f"Based on {len(history)} prior sessions and current biometrics.",
        "alternatives": [g for g in ("focus", "relaxation", "meditation") if g != goal],
        "personalization_factors": {
            "history_length": len(history),
            "avg_effectiveness": effectiveness,
        },
    }


@router.post("/recommend")
def get_recommendation(
    request: RecommendationRequest, caller: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Recommend a goal and protocol for the caller; readings need the biometric choice."""
    user_id = require_same_account(request.user_id, caller)
    if request.current_biometrics is not None:
        require_biometric_choice(user_id)
    rec = _recommendation(user_id, request.current_biometrics, request.preferred_goals)
    return {
        "user_id": user_id,
        "recommendation": {
            "goal": rec["recommended_goal"],
            "protocol": rec["recommended_protocol"],
            "optimal_time": rec["optimal_time"],
            "predicted_effectiveness": rec["predicted_effectiveness"],
            "confidence": rec["confidence"],
            "reasoning": rec["reasoning"],
        },
        "alternatives": rec["alternatives"],
        "personalization_factors": rec["personalization_factors"],
    }


@router.post("/recommend/schedule")
def get_schedule(
    request: ScheduleRecommendationRequest, caller: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Plan a goal per day for the caller from biorhythm cycles, or the requested goals."""
    user_id = require_same_account(request.user_id, caller)
    with _LOCK:
        birth = _birth_dates.get(user_id)
    today = datetime.now(UTC).date()
    schedule: list[dict[str, Any]] = []
    optimal_hours = {
        "focus": 10,
        "relaxation": 20,
        "meditation": 6,
        "energy": 8,
        "sleep": 22,
    }
    for offset in range(request.days_ahead):
        target = today + timedelta(days=offset)
        if birth is not None:
            cycles = _biorhythm_cycles(birth, target)
            activities = _state._optimal_activities(cycles)
            critical = _critical_days(cycles)
            composite = sum(cycles.values()) / len(cycles)
        else:
            activities = []
            critical = []
            composite = 0.0
        if "focus_work" in activities or "learning" in activities:
            recommended_goal = "focus"
        elif "meditation" in activities or "spiritual_practice" in activities:
            recommended_goal = "meditation"
        elif "calm_activities" in activities:
            recommended_goal = "relaxation"
        else:
            recommended_goal = request.goals[0] if request.goals else "balance"
        schedule.append(
            {
                "date": target.isoformat(),
                "recommended_goal": recommended_goal,
                "optimal_hour": optimal_hours.get(recommended_goal, 12),
                "biorhythm_composite": round(composite, 2),
                "critical_cycles": critical,
            }
        )
    return {"user_id": user_id, "schedule": schedule}


# -----------------------------------------------------------------------------
# Adaptive protocol routes
# -----------------------------------------------------------------------------


@router.post("/protocol/generate")
def generate_protocol(
    request: ProtocolGenerationRequest, caller: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Build a template protocol for a goal, adjusted for high stress or low HRV.

    A supplied current state carries readings and needs the biometric choice.
    """
    require_same_account(request.user_id, caller)
    if request.current_state is not None:
        require_biometric_choice(caller)
    goal = request.goal.lower()
    base_freq_map = {
        "focus": 150.0,
        "relaxation": 110.0,
        "meditation": 90.0,
        "sleep": 60.0,
        "energy": 180.0,
    }
    beat_freq_map = {
        "focus": 15.0,
        "relaxation": 10.0,
        "meditation": 6.0,
        "sleep": 2.0,
        "energy": 20.0,
    }
    base_freq = base_freq_map.get(goal, 120.0)
    beat_freq = beat_freq_map.get(goal, 10.0)
    protocol: dict[str, Any] = {
        "base_frequency": base_freq,
        "carrier_frequency": base_freq,
        "beat_frequency": beat_freq,
        "modulation_depth": 0.7,
        "visual_intensity": 0.5,
        "session_duration": 1200,
        "ramp_duration": 60,
    }
    adaptations: list[str] = []
    if request.current_state is not None:
        if request.current_state.stress_index and request.current_state.stress_index > 70:
            protocol["beat_frequency"] = max(6.0, protocol["beat_frequency"] - 2.0)
            adaptations.append("Reduced beat frequency for high stress")
        if request.current_state.hrv_rmssd and request.current_state.hrv_rmssd < 25:
            adaptations.append("Low HRV — gentler modulation")
    return {
        "goal": request.goal,
        "protocol": protocol,
        "adaptations": adaptations,
        "reasoning": f"Generated for goal '{goal}' using deterministic templates.",
    }


@router.post("/protocol/real-time-adjust")
def real_time_adjust(
    request: RealTimeAdjustRequest, caller: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Adjust a running protocol for stress, low HRV and the final ramp-down.

    The current biometrics are the caller's readings and need the biometric choice.
    """
    require_biometric_choice(caller)
    new_protocol = dict(request.current_protocol)
    bio = request.current_biometrics
    total_duration = request.current_protocol.get("session_duration", 900)
    progress = request.elapsed_seconds / total_duration if total_duration > 0 else 0.0

    adjustments: list[dict[str, Any]] = []
    adjustments.extend(_apply_stress_adjustments(new_protocol, bio.stress_index))
    adjustments.extend(_apply_hrv_adjustments(new_protocol, bio.hrv_rmssd))
    adjustments.extend(_apply_rampdown(new_protocol, progress))

    return {
        "session_id": request.session_id,
        "elapsed_seconds": request.elapsed_seconds,
        "progress_percent": round(progress * 100, 1),
        "original_protocol": request.current_protocol,
        "adjusted_protocol": new_protocol,
        "adjustments": adjustments,
        "adjustment_count": len(adjustments),
    }


# -----------------------------------------------------------------------------
# Learning routes
# -----------------------------------------------------------------------------


@router.post("/learn/session")
def record_session_outcome(
    request: SessionOutcomeRequest, caller: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Record a session outcome for the caller's learned patterns.

    Readings recorded with the outcome need the biometric choice.
    """
    user_id = require_same_account(request.user_id, caller)
    if request.biometrics:
        require_biometric_choice(user_id)
    entry: _state._SessionOutcome = {
        "goal": request.goal,
        "protocol": request.protocol,
        "effectiveness": request.effectiveness,
        "duration": request.duration,
        "biometrics": request.biometrics,
    }
    checked(entry)
    with _LOCK:
        # Publish matching snapshots. When a goal's last outcome leaves, its key leaves too.
        history = [*_session_outcomes.get(user_id, ()), entry][-RECORDS_PER_ACCOUNT:]
        by_goal: dict[str, list[float]] = {}
        for outcome in history:
            by_goal.setdefault(outcome["goal"], []).append(outcome["effectiveness"])
        _session_outcomes[user_id] = history
        _user_patterns[user_id] = {"goal_effectiveness": by_goal}
    return {
        "status": "recorded",
        "user_id": user_id,
        "message": "Session outcome recorded for learning",
    }


@router.get("/learn/patterns/{user_id}")
def get_learned_patterns(
    user_id: str, caller: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Return the caller's recorded outcomes per goal."""
    require_same_account(user_id, caller)
    with _LOCK:
        patterns = dict(_user_patterns.get(user_id, {}))
        history_count = len(_session_outcomes.get(user_id, []))
    return {
        "user_id": user_id,
        "sessions_recorded": history_count,
        "patterns": patterns,
        "learning_status": "sufficient" if history_count >= 5 else "needs_more_data",
    }


# -----------------------------------------------------------------------------
# AI coach chat routes (deterministic template-based)
# -----------------------------------------------------------------------------


@router.post("/coach/chat")
def chat_with_coach(
    request: ChatRequest, caller: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Answer with a template reply for the detected mood and keep the caller's history."""
    user_id = require_same_account(request.user_id, caller)
    try:
        style = CoachingStyle(request.style.lower())
    except ValueError:
        style = CoachingStyle.ENCOURAGING
    mood = _detect_mood(request.message)
    reply = {
        "message": _STYLE_REPLIES.get(style.value, _STYLE_REPLIES["encouraging"]),
        "suggestions": _SUGGESTIONS_BY_MOOD.get(mood, []),
        "encouragement": "Every session is progress.",
        "next_steps": ["Breathe", "Choose a protocol", "Start a session"],
    }
    entry = {
        "role": "user",
        "message": request.message,
        "timestamp": datetime.now(UTC).isoformat(),
    }
    with _LOCK:
        history = _chat_history.setdefault(user_id, [])
        history.append(entry)
        history.append(
            {
                "role": "coach",
                "message": reply["message"],
                "timestamp": datetime.now(UTC).isoformat(),
            }
        )
        del history[:-MAX_CHAT_HISTORY]
    return {
        "user_id": user_id,
        "response": reply,
        "mood_detected": mood,
        "relevant_protocols": [f"{g}_default" for g in reply["suggestions"]],
        "coaching_style": style.value,
    }


@router.get("/coach/styles")
def list_coaching_styles() -> dict[str, Any]:
    """List the coaching styles and their descriptions."""
    return {
        "styles": [
            {
                "value": style.value,
                "name": style.value.title(),
                "description": _STYLE_DESCRIPTIONS[style.value],
            }
            for style in CoachingStyle
        ]
    }


@router.get("/coach/history/{user_id}")
def get_chat_history(
    user_id: str,
    limit: int = Query(20, ge=1, le=MAX_CHAT_HISTORY),
    caller: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the caller's most recent chat entries."""
    require_same_account(user_id, caller)
    with _LOCK:
        history = list(_chat_history.get(user_id, ()))
    trimmed = history[-limit:]
    return {
        "user_id": user_id,
        "message_count": len(history),
        "history": trimmed,
    }


# -----------------------------------------------------------------------------
# Configuration routes
# -----------------------------------------------------------------------------


@router.post("/config/api-key")
def set_api_key(
    request: APIKeyRequest, _operator: str = Depends(require_operator)
) -> dict[str, Any]:
    """Select the provider this process reports; operators only, the key is not stored."""
    try:
        provider = AIModelProvider(request.provider.lower())
    except ValueError as exc:
        raise HTTPException(400, "Invalid provider. Use: openai or anthropic") from exc
    with _LOCK:
        _config["provider"] = provider.value
    return {
        "status": "configured",
        "provider": provider.value,
        "message": f"Provider {provider.value} selected; the API key was not stored",
    }


@router.get("/status")
def get_status(caller: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return service features, provider and two counts for the signed-in account.

    Each count is one if the caller has the corresponding record and zero otherwise.
    """
    with _LOCK:
        provider = _config["provider"]
        users_with_biorhythm = int(caller in _birth_dates)
        users_with_patterns = int(caller in _user_patterns)
    return {
        "phase": 21,
        "name": "Advanced AI & Personalization",
        "status": "active",
        "features": {
            "biorhythm_calculation": True,
            "predictive_recommendations": True,
            "adaptive_protocols": True,
            "ai_coaching": True,
            "real_time_adjustment": True,
        },
        "ai_provider": provider,
        "users_with_biorhythm": users_with_biorhythm,
        "users_with_patterns": users_with_patterns,
    }
