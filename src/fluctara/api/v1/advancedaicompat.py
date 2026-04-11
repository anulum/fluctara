# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Advanced AI Standalone Compatibility (Batch C)
"""Standalone-compatible /api/v3/advanced-ai/* routes.

Ports the 14 routes exposed by `add_phase21_endpoints.py` in the CCW
standalone application — biorhythm calculation, predictive
recommendations, adaptive protocol generation, session outcome learning,
coaching chat, and configuration.

All biorhythm and recommendation logic is implemented in closed form.
No external LLM or third-party AI provider is contacted at the route
layer — API-key configuration is accepted and stored but never used.
"""

from __future__ import annotations

import math
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum
from threading import RLock
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v3/advanced-ai", tags=["advanced-ai"])


class CoachingStyle(StrEnum):
    ENCOURAGING = "encouraging"
    ANALYTICAL = "analytical"
    MEDITATIVE = "meditative"
    SCIENTIFIC = "scientific"
    HOLISTIC = "holistic"


class AIModelProvider(StrEnum):
    OPENAI = "openai"
    ANTHROPIC = "anthropic"


_STYLE_DESCRIPTIONS: dict[CoachingStyle, str] = {
    CoachingStyle.ENCOURAGING: "Motivational and supportive, celebrates progress",
    CoachingStyle.ANALYTICAL: "Data-driven, explains the science behind recommendations",
    CoachingStyle.MEDITATIVE: "Calm and mindful, speaks with peaceful wisdom",
    CoachingStyle.SCIENTIFIC: "Evidence-based, references neuroscience research",
    CoachingStyle.HOLISTIC: "Considers mind, body, and spirit integration",
}


class BirthDateRequest(BaseModel):
    user_id: str = Field(..., min_length=1)
    birth_date: str = Field(..., description="Birth date in ISO format YYYY-MM-DD")


class BiometricContext(BaseModel):
    heart_rate: float | None = 70.0
    hrv_rmssd: float | None = 40.0
    stress_index: float | None = 50.0
    focus_score: float | None = 50.0
    relaxation_score: float | None = 50.0


class RecommendationRequest(BaseModel):
    user_id: str = Field(..., min_length=1)
    current_biometrics: BiometricContext | None = None
    preferred_goals: list[str] | None = None


class ProtocolGenerationRequest(BaseModel):
    goal: str = Field(..., min_length=1)
    user_id: str | None = None
    user_profile: dict[str, Any] | None = None
    current_state: BiometricContext | None = None


class SessionOutcomeRequest(BaseModel):
    user_id: str = Field(..., min_length=1)
    goal: str
    protocol: str
    effectiveness: float = Field(..., ge=0.0, le=100.0)
    duration: int = Field(..., gt=0)
    biometrics: dict[str, Any] | None = None


class ChatRequest(BaseModel):
    user_id: str = Field(..., min_length=1)
    message: str = Field(..., min_length=1)
    style: str = "encouraging"
    context: dict[str, Any] | None = None


class APIKeyRequest(BaseModel):
    provider: str = Field(..., description="openai or anthropic")
    api_key: str = Field(..., min_length=10)


class ScheduleRecommendationRequest(BaseModel):
    user_id: str
    days_ahead: int = Field(7, ge=1, le=30)
    goals: list[str] = Field(default_factory=lambda: ["focus", "relaxation", "meditation"])


class RealTimeAdjustRequest(BaseModel):
    session_id: str
    current_protocol: dict[str, Any]
    current_biometrics: BiometricContext
    elapsed_seconds: int = Field(..., ge=0)


_LOCK = RLock()
_birth_dates: dict[str, date] = {}
_session_outcomes: dict[str, list[dict[str, Any]]] = {}
_user_patterns: dict[str, dict[str, Any]] = {}
_chat_history: dict[str, list[dict[str, Any]]] = {}
_config: dict[str, Any] = {"provider": AIModelProvider.OPENAI.value, "api_key_set": False}


# -----------------------------------------------------------------------------
# Biorhythm math (closed form)
# -----------------------------------------------------------------------------

_PHYSICAL_CYCLE = 23.0
_EMOTIONAL_CYCLE = 28.0
_INTELLECTUAL_CYCLE = 33.0
_INTUITIVE_CYCLE = 38.0


def _biorhythm_cycles(birth: date, target: date) -> dict[str, float]:
    days = (target - birth).days
    return {
        "physical": math.sin(2.0 * math.pi * days / _PHYSICAL_CYCLE),
        "emotional": math.sin(2.0 * math.pi * days / _EMOTIONAL_CYCLE),
        "intellectual": math.sin(2.0 * math.pi * days / _INTELLECTUAL_CYCLE),
        "intuitive": math.sin(2.0 * math.pi * days / _INTUITIVE_CYCLE),
    }


def _critical_days(cycles: dict[str, float]) -> list[str]:
    return [name for name, value in cycles.items() if abs(value) < 0.1]


def _optimal_activities(cycles: dict[str, float]) -> list[str]:
    activities: list[str] = []
    if cycles["physical"] > 0.5:
        activities.append("exercise")
    if cycles["intellectual"] > 0.5:
        activities.append("focus_work")
        activities.append("learning")
    if cycles["emotional"] > 0.5:
        activities.append("calm_activities")
    if cycles["intuitive"] > 0.5:
        activities.append("meditation")
        activities.append("spiritual_practice")
    if not activities:
        activities.append("rest")
    return activities


# -----------------------------------------------------------------------------
# Biorhythm routes
# -----------------------------------------------------------------------------


@router.post("/biorhythm/set-birthdate")
def set_birth_date(request: BirthDateRequest) -> dict[str, Any]:
    try:
        parsed = datetime.fromisoformat(request.birth_date).date()
    except ValueError as exc:
        raise HTTPException(400, f"Invalid date format: {exc}") from exc
    with _LOCK:
        _birth_dates[request.user_id] = parsed
    return {
        "status": "success",
        "message": "Birth date set successfully",
        "user_id": request.user_id,
    }


def _require_birth(user_id: str) -> date:
    with _LOCK:
        birth = _birth_dates.get(user_id)
    if birth is None:
        raise HTTPException(404, "Birth date not set. Use /biorhythm/set-birthdate first.")
    return birth


@router.get("/biorhythm/{user_id}")
def get_biorhythm(user_id: str, target_date: str | None = None) -> dict[str, Any]:
    birth = _require_birth(user_id)
    if target_date is not None:
        try:
            target = datetime.fromisoformat(target_date).date()
        except ValueError as exc:
            raise HTTPException(400, f"Invalid date format: {exc}") from exc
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
        "optimal_activities": _optimal_activities(cycles),
    }


@router.get("/biorhythm/{user_id}/forecast")
def get_biorhythm_forecast(user_id: str, days: int = 7) -> dict[str, Any]:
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
                "optimal_activities": _optimal_activities(cycles),
            }
        )
    return {"user_id": user_id, "forecast_days": days, "forecast": forecast}


# -----------------------------------------------------------------------------
# Predictive recommendation routes
# -----------------------------------------------------------------------------


def _recommendation(
    user_id: str,
    bio: BiometricContext | None,
    preferred_goals: list[str] | None,
) -> dict[str, Any]:
    goal = "relaxation"
    if preferred_goals:
        goal = preferred_goals[0]
    elif bio and bio.stress_index and bio.stress_index > 60:
        goal = "stress_relief"
    elif bio and bio.focus_score and bio.focus_score > 60:
        goal = "focus"
    with _LOCK:
        history = _session_outcomes.get(user_id, [])
    effectiveness = sum(o["effectiveness"] for o in history) / len(history) if history else 60.0
    now = datetime.now(UTC)
    return {
        "recommended_goal": goal,
        "recommended_protocol": f"{goal}_default",
        "optimal_time": now.isoformat(),
        "predicted_effectiveness": round(effectiveness, 1),
        "confidence": round(min(1.0, 0.4 + len(history) * 0.05), 2),
        "reasoning": f"Based on {len(history)} prior sessions and current biometrics.",
        "alternatives": [g for g in ("focus", "relaxation", "meditation") if g != goal],
        "personalization_factors": {
            "history_length": len(history),
            "avg_effectiveness": round(effectiveness, 1),
        },
    }


@router.post("/recommend")
def get_recommendation(request: RecommendationRequest) -> dict[str, Any]:
    rec = _recommendation(request.user_id, request.current_biometrics, request.preferred_goals)
    return {
        "user_id": request.user_id,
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
def get_schedule(request: ScheduleRecommendationRequest) -> dict[str, Any]:
    birth = _birth_dates.get(request.user_id)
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
            activities = _optimal_activities(cycles)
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
    return {"user_id": request.user_id, "schedule": schedule}


# -----------------------------------------------------------------------------
# Adaptive protocol routes
# -----------------------------------------------------------------------------


@router.post("/protocol/generate")
def generate_protocol(request: ProtocolGenerationRequest) -> dict[str, Any]:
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
    adaptations: list[str] = []
    if request.current_state is not None:
        if request.current_state.stress_index and request.current_state.stress_index > 70:
            beat_freq = max(6.0, beat_freq - 2.0)
            adaptations.append("Reduced beat frequency for high stress")
        if request.current_state.hrv_rmssd and request.current_state.hrv_rmssd < 25:
            adaptations.append("Low HRV — gentler modulation")
    return {
        "goal": request.goal,
        "protocol": {
            "base_frequency": base_freq,
            "carrier_frequency": base_freq,
            "beat_frequency": beat_freq,
            "modulation_depth": 0.7,
            "visual_intensity": 0.5,
            "session_duration": 1200,
            "ramp_duration": 60,
        },
        "adaptations": adaptations,
        "reasoning": f"Generated for goal '{goal}' using deterministic templates.",
    }


def _apply_stress_adjustments(
    protocol: dict[str, Any], bio: BiometricContext
) -> list[dict[str, Any]]:
    if not (bio.stress_index and bio.stress_index > 70):
        return []
    adjustments: list[dict[str, Any]] = []
    if protocol.get("beat_frequency", 10) > 8:
        protocol["beat_frequency"] = max(6.0, protocol["beat_frequency"] - 2.0)
        adjustments.append(
            {
                "parameter": "beat_frequency",
                "change": "decreased",
                "reason": "high stress detected",
            }
        )
    if protocol.get("visual_intensity", 0.5) > 0.3:
        protocol["visual_intensity"] = max(0.2, protocol["visual_intensity"] - 0.1)
        adjustments.append(
            {
                "parameter": "visual_intensity",
                "change": "decreased",
                "reason": "reducing stimulation for stress",
            }
        )
    return adjustments


def _apply_hrv_adjustments(protocol: dict[str, Any], bio: BiometricContext) -> list[dict[str, Any]]:
    if not (bio.hrv_rmssd and bio.hrv_rmssd < 25):
        return []
    protocol["modulation_depth"] = min(protocol.get("modulation_depth", 0.4) * 0.9, 0.6)
    return [
        {
            "parameter": "modulation_depth",
            "change": "decreased",
            "reason": "low HRV indicates need for gentler approach",
        }
    ]


def _apply_rampdown(protocol: dict[str, Any], progress: float) -> list[dict[str, Any]]:
    if progress <= 0.8:
        return []
    protocol["beat_frequency"] = max(2.0, protocol.get("beat_frequency", 10) * 0.85)
    protocol["visual_intensity"] = max(0.1, protocol.get("visual_intensity", 0.3) * 0.7)
    return [
        {
            "parameter": "multiple",
            "change": "ramping down",
            "reason": "session ending phase",
        }
    ]


@router.post("/protocol/real-time-adjust")
def real_time_adjust(request: RealTimeAdjustRequest) -> dict[str, Any]:
    new_protocol = dict(request.current_protocol)
    bio = request.current_biometrics
    total_duration = request.current_protocol.get("session_duration", 900)
    progress = request.elapsed_seconds / total_duration if total_duration > 0 else 0.0

    adjustments: list[dict[str, Any]] = []
    adjustments.extend(_apply_stress_adjustments(new_protocol, bio))
    adjustments.extend(_apply_hrv_adjustments(new_protocol, bio))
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
def record_session_outcome(request: SessionOutcomeRequest) -> dict[str, Any]:
    entry = {
        "goal": request.goal,
        "protocol": request.protocol,
        "effectiveness": request.effectiveness,
        "duration": request.duration,
        "biometrics": request.biometrics,
    }
    with _LOCK:
        _session_outcomes.setdefault(request.user_id, []).append(entry)
        patterns = _user_patterns.setdefault(request.user_id, {})
        goal_effectiveness = patterns.setdefault("goal_effectiveness", {})
        goal_effectiveness.setdefault(request.goal, []).append(request.effectiveness)
    return {
        "status": "recorded",
        "user_id": request.user_id,
        "message": "Session outcome recorded for learning",
    }


@router.get("/learn/patterns/{user_id}")
def get_learned_patterns(user_id: str) -> dict[str, Any]:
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


def _detect_mood(message: str) -> str:
    lower = message.lower()
    if any(w in lower for w in ("stressed", "anxious", "worried", "overwhelmed")):
        return "stressed"
    if any(w in lower for w in ("tired", "exhausted", "sleepy")):
        return "tired"
    if any(w in lower for w in ("happy", "great", "excited")):
        return "positive"
    if any(w in lower for w in ("sad", "down", "depressed")):
        return "low"
    return "neutral"


def _style_reply(style: CoachingStyle, mood: str) -> dict[str, Any]:
    replies = {
        CoachingStyle.ENCOURAGING: "You are doing great. Let us take the next step together.",
        CoachingStyle.ANALYTICAL: "Your reported state suggests a specific protocol family.",
        CoachingStyle.MEDITATIVE: "Take a slow breath. Be present with this moment.",
        CoachingStyle.SCIENTIFIC: "Neuroscience evidence supports a targeted approach here.",
        CoachingStyle.HOLISTIC: "Let us consider mind, body, and spirit in balance.",
    }
    suggestions_by_mood = {
        "stressed": ["relaxation", "stress_relief"],
        "tired": ["sleep", "recovery"],
        "low": ["meditation", "relaxation"],
        "positive": ["focus", "creativity"],
        "neutral": ["meditation", "focus"],
    }
    return {
        "message": replies[style],
        "suggestions": suggestions_by_mood.get(mood, []),
        "encouragement": "Every session is progress.",
        "next_steps": ["Breathe", "Choose a protocol", "Start a session"],
    }


@router.post("/coach/chat")
def chat_with_coach(request: ChatRequest) -> dict[str, Any]:
    try:
        style = CoachingStyle(request.style.lower())
    except ValueError:
        style = CoachingStyle.ENCOURAGING
    mood = _detect_mood(request.message)
    reply = _style_reply(style, mood)
    entry = {
        "role": "user",
        "message": request.message,
        "timestamp": datetime.now(UTC).isoformat(),
    }
    with _LOCK:
        _chat_history.setdefault(request.user_id, []).append(entry)
        _chat_history[request.user_id].append(
            {
                "role": "coach",
                "message": reply["message"],
                "timestamp": datetime.now(UTC).isoformat(),
            }
        )
    return {
        "user_id": request.user_id,
        "response": reply,
        "mood_detected": mood,
        "relevant_protocols": [f"{g}_default" for g in reply["suggestions"]],
        "coaching_style": style.value,
    }


@router.get("/coach/styles")
def list_coaching_styles() -> dict[str, Any]:
    return {
        "styles": [
            {
                "value": style.value,
                "name": style.value.title(),
                "description": _STYLE_DESCRIPTIONS[style],
            }
            for style in CoachingStyle
        ]
    }


@router.get("/coach/history/{user_id}")
def get_chat_history(user_id: str, limit: int = 20) -> dict[str, Any]:
    with _LOCK:
        history = list(_chat_history.get(user_id, ()))
    trimmed = history[-limit:] if limit > 0 else history
    return {
        "user_id": user_id,
        "message_count": len(history),
        "history": trimmed,
    }


# -----------------------------------------------------------------------------
# Configuration routes
# -----------------------------------------------------------------------------


@router.post("/config/api-key")
def set_api_key(request: APIKeyRequest) -> dict[str, Any]:
    try:
        provider = AIModelProvider(request.provider.lower())
    except ValueError as exc:
        raise HTTPException(400, "Invalid provider. Use: openai or anthropic") from exc
    with _LOCK:
        _config["provider"] = provider.value
        _config["api_key_set"] = True
    return {
        "status": "configured",
        "provider": provider.value,
        "message": f"API key set for {provider.value}",
    }


@router.get("/status")
def get_status() -> dict[str, Any]:
    with _LOCK:
        provider = _config["provider"]
        users_with_biorhythm = len(_birth_dates)
        users_with_patterns = len(_user_patterns)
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
