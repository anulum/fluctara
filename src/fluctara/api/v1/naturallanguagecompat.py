# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Natural Language Standalone Compatibility (Batch C)
"""Standalone-compatible /api/v2/natural-language/* routes.

Ports the 7 routes exposed by `add_phase6d_endpoints.py` in the CCW
standalone application — NL status, text processing with intent
detection, suggestions, structured protocol lookup, conversation
context management, and intent catalogue.

Intent detection is keyword-based (closed form, no NLP model).
Conversation context is stored in memory keyed by session id.
"""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from threading import RLock
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id

router = APIRouter(prefix="/api/v2/natural-language", tags=["natural-language"])


class NLIntent(StrEnum):
    START_SESSION = "start_session"
    STOP_SESSION = "stop_session"
    GET_RECOMMENDATION = "get_recommendation"
    SHOW_PROGRESS = "show_progress"
    ADJUST_INTENSITY = "adjust_intensity"
    HELP = "help"
    UNKNOWN = "unknown"


_INTENT_KEYWORDS: dict[NLIntent, list[str]] = {
    NLIntent.START_SESSION: ["start", "begin", "launch", "initiate"],
    NLIntent.STOP_SESSION: ["stop", "end", "finish", "quit", "cancel"],
    NLIntent.GET_RECOMMENDATION: ["recommend", "suggest", "what should"],
    NLIntent.SHOW_PROGRESS: ["progress", "history", "stats", "report"],
    NLIntent.ADJUST_INTENSITY: ["louder", "quieter", "increase", "decrease", "adjust"],
    NLIntent.HELP: ["help", "how", "guide", "explain"],
}

_GOAL_KEYWORDS: dict[str, list[str]] = {
    "relaxation": ["relax", "calm", "unwind", "stress"],
    "focus": ["focus", "concentrate", "work", "study"],
    "sleep": ["sleep", "rest", "bedtime", "tired"],
    "meditation": ["meditate", "mindful", "present"],
    "energy": ["energy", "energise", "energize", "boost", "wake"],
    "creativity": ["create", "creative", "inspiration", "flow"],
}


class NLProcessRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=1000)
    session_id: str = "default"
    user_preferences: dict[str, Any] | None = None
    language: str = "en"


class SuggestionsRequest(BaseModel):
    partial_text: str = Field(..., min_length=1)
    language: str = "en"


class StructuredProtocolRequest(BaseModel):
    goal: str
    duration: int = Field(..., ge=1, le=180)
    intensity: float = Field(0.5, ge=0.0, le=1.0)
    modality: str = "audio"


_LOCK = RLock()
# Owner-namespaced conversation store: user_id -> session_id -> messages. Keyed by
# the authenticated caller so one account cannot read, enumerate, or clear another
# account's natural-language conversation history (which carries their free-text
# wellness prompts). A session_id belonging to another user is indistinguishable
# from a missing one within the caller's own namespace.
_conversations: dict[str, dict[str, list[dict[str, Any]]]] = {}


def _detect_intent(text: str) -> NLIntent:
    lowered = text.lower()
    for intent, keywords in _INTENT_KEYWORDS.items():
        if any(kw in lowered for kw in keywords):
            return intent
    return NLIntent.UNKNOWN


def _detect_goal(text: str) -> str | None:
    lowered = text.lower()
    for goal, keywords in _GOAL_KEYWORDS.items():
        if any(kw in lowered for kw in keywords):
            return goal
    return None


# -----------------------------------------------------------------------------
# Routes
# -----------------------------------------------------------------------------


@router.get("/status")
def get_nl_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    with _LOCK:
        conversation_count = len(_conversations.get(user_id, {}))
    return {
        "service": "natural-language",
        "status": "operational",
        "supported_languages": ["en", "sk", "de", "fr", "es"],
        "active_conversations": conversation_count,
        "supported_intents": [i.value for i in NLIntent],
    }


@router.post("/process")
def process_natural_language(
    request: NLProcessRequest, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    intent = _detect_intent(request.text)
    goal = _detect_goal(request.text)
    entry = {
        "role": "user",
        "text": request.text,
        "intent": intent.value,
        "goal": goal,
        "timestamp": datetime.now(UTC).isoformat(),
    }
    with _LOCK:
        _conversations.setdefault(user_id, {}).setdefault(request.session_id, []).append(entry)
    response_text = {
        NLIntent.START_SESSION: f"Starting a {goal or 'default'} session.",
        NLIntent.STOP_SESSION: "Session stopped.",
        NLIntent.GET_RECOMMENDATION: f"I recommend a {goal or 'relaxation'} protocol.",
        NLIntent.SHOW_PROGRESS: "Showing your recent progress.",
        NLIntent.ADJUST_INTENSITY: "Intensity adjusted.",
        NLIntent.HELP: "I can help you start sessions, get recommendations, or show progress.",
        NLIntent.UNKNOWN: "I didn't catch that. Try asking for a session or recommendation.",
    }[intent]
    assistant_entry = {
        "role": "assistant",
        "text": response_text,
        "timestamp": datetime.now(UTC).isoformat(),
    }
    with _LOCK:
        _conversations.setdefault(user_id, {}).setdefault(request.session_id, []).append(
            assistant_entry
        )
    return {
        "session_id": request.session_id,
        "intent": intent.value,
        "detected_goal": goal,
        "response": response_text,
        "confidence": 0.85 if intent != NLIntent.UNKNOWN else 0.35,
        "language": request.language,
    }


@router.post("/suggestions")
def get_suggestions(request: SuggestionsRequest) -> dict[str, Any]:
    partial = request.partial_text.lower()
    candidates = [
        "Start a relaxation session",
        "Start a focus session",
        "Start a meditation session",
        "Show my progress",
        "Recommend a protocol for sleep",
        "Increase intensity",
        "Stop the current session",
        "How do I begin?",
    ]
    suggestions = [c for c in candidates if partial in c.lower()]
    return {
        "partial_text": request.partial_text,
        "suggestions": suggestions[:5],
        "language": request.language,
    }


@router.post("/protocol")
def get_protocol_from_structured(request: StructuredProtocolRequest) -> dict[str, Any]:
    goal_frequency_map = {
        "relaxation": 10.0,
        "focus": 15.0,
        "sleep": 2.0,
        "meditation": 6.0,
        "energy": 20.0,
        "creativity": 7.5,
    }
    frequency = goal_frequency_map.get(request.goal)
    if frequency is None:
        raise HTTPException(400, f"Unknown goal: {request.goal}")
    return {
        "goal": request.goal,
        "protocol": {
            "name": f"{request.goal}_{request.duration}min",
            "frequency_hz": frequency,
            "duration_minutes": request.duration,
            "intensity": request.intensity,
            "modality": request.modality,
        },
    }


@router.get("/conversation/{session_id}")
def get_conversation(
    session_id: str, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    with _LOCK:
        entries = list(_conversations.get(user_id, {}).get(session_id, ()))
    return {
        "session_id": session_id,
        "message_count": len(entries),
        "messages": entries,
    }


@router.delete("/conversation/{session_id}")
def clear_conversation(
    session_id: str, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    with _LOCK:
        removed = _conversations.get(user_id, {}).pop(session_id, None)
    return {
        "session_id": session_id,
        "cleared": removed is not None,
        "messages_removed": len(removed) if removed else 0,
    }


@router.get("/intents")
def get_supported_intents() -> dict[str, Any]:
    return {
        "intents": [
            {
                "id": intent.value,
                "keywords": _INTENT_KEYWORDS.get(intent, []),
            }
            for intent in NLIntent
        ]
    }
