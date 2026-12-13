# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Natural Language Standalone Compatibility (Batch C)
"""Compatibility routes for typed requests under ``/api/v2/natural-language``.

The selected catalogue recognises whole words and phrases. A match describes
the request only. The client decides whether to act on that interpretation.

Conversations are per-account process state (``user_id`` → ``session_id`` → messages),
bounded by :data:`MAX_SESSIONS_PER_ACCOUNT` and :data:`MAX_MESSAGES_PER_SESSION`, and lost
on restart.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from threading import RLock
from typing import Annotated, Any, TypeVar
from unicodedata import normalize

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.natural_language_catalogue import CATALOGUES, Language, NLIntent

router = APIRouter(prefix="/api/v2/natural-language", tags=["natural-language"])


PreferenceValue = bool | int | float | Annotated[str, Field(max_length=256)]
"""A flat preference value; nested structures are not stored."""


class NLProcessRequest(BaseModel):
    """One typed request and the conversation it belongs to."""

    model_config = ConfigDict(allow_inf_nan=False)
    text: str = Field(..., min_length=1, max_length=1000, pattern=r"\S")
    session_id: str = Field("default", min_length=1, max_length=128, pattern=r"^[^/\\\s\p{Cc}]+$")
    user_preferences: Annotated[dict[str, PreferenceValue], Field(max_length=32)] | None = None
    language: Language = "en"

    @field_validator("session_id")
    @classmethod
    def addressable_session(cls, value: str) -> str:
        """Reject dot segments that clients normalise away in conversation URLs."""
        if value in (".", ".."):
            raise ValueError("Use a session ID that can be retrieved as a path segment")
        return value


class SuggestionsRequest(BaseModel):
    """A partially typed request to complete."""

    partial_text: str = Field(..., min_length=1, max_length=1000, pattern=r"\S")
    language: Language = "en"


class StructuredProtocolRequest(BaseModel):
    """A goal, duration and intensity chosen in the interface rather than typed."""

    model_config = ConfigDict(allow_inf_nan=False)
    goal: str = Field(min_length=1, max_length=64, pattern=r"\S")
    duration: int = Field(..., strict=True, ge=1, le=180)
    intensity: float = Field(0.5, strict=True, ge=0.0, le=1.0)
    modality: str = Field("audio", max_length=32, pattern=r"\S")


_LOCK = RLock()
# Owner-namespaced conversation store: user_id -> session_id -> messages. Keyed by
# the authenticated caller so one account cannot read, enumerate, or clear another
# account's natural-language conversation history (which carries their free-text
# wellness prompts). A session_id belonging to another user is indistinguishable
# from a missing one within the caller's own namespace.
_conversations: dict[str, dict[str, list[dict[str, Any]]]] = {}

MAX_SESSIONS_PER_ACCOUNT = 50
"""Most conversations one account may hold."""

MAX_MESSAGES_PER_SESSION = 200
"""Most messages kept in one conversation; the oldest are dropped."""


_Key = TypeVar("_Key", bound=str)


def _fold(text: str) -> str:
    """Compare canonically equivalent spellings without changing the saved prompt."""
    return normalize("NFC", text.casefold())


def _first_match(text: str, keywords: dict[_Key, tuple[str, ...]]) -> _Key | None:
    """Find the earliest whole phrase in space-delimited, padded text."""
    best = None
    earliest = len(text)
    for key, synonyms in keywords.items():
        for phrase in synonyms:
            position = text.find(f" {phrase.casefold()} ")
            if 0 <= position < earliest:
                best = key
                earliest = position
    return best


@router.get("/status")
def get_nl_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """List available catalogues and the caller’s active conversation count."""
    with _LOCK:
        conversation_count = len(_conversations.get(user_id, {}))
    return {
        "service": "natural-language",
        "status": "operational",
        "supported_languages": list(CATALOGUES),
        "active_conversations": conversation_count,
        "supported_intents": [i.value for i in NLIntent],
    }


@router.post("/process")
def process_natural_language(
    request: NLProcessRequest, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Interpret a prompt and append its complete turn without executing a command."""
    catalogue = CATALOGUES[request.language]
    words = " " + " ".join(re.findall(r"\w+", _fold(request.text))) + " "
    intent = _first_match(words, catalogue.intents) or NLIntent.UNKNOWN
    goal = _first_match(words, catalogue.goals)
    response_text = catalogue.replies[intent]
    if intent in (NLIntent.START_SESSION, NLIntent.GET_RECOMMENDATION):
        label = f" ({catalogue.goals[goal][0]})" if goal else ""
        response_text += label + "."
    with _LOCK:
        sessions = _conversations.setdefault(user_id, {})
        if request.session_id not in sessions and len(sessions) >= MAX_SESSIONS_PER_ACCOUNT:
            raise HTTPException(
                409, f"At most {MAX_SESSIONS_PER_ACCOUNT} conversations may be held"
            )
        messages = sessions.setdefault(request.session_id, [])
        timestamp = datetime.now(UTC).isoformat()
        messages.extend(
            (
                {
                    "role": "user",
                    "text": request.text,
                    "intent": intent.value,
                    "goal": goal,
                    "timestamp": timestamp,
                },
                {"role": "assistant", "text": response_text, "timestamp": timestamp},
            )
        )
        del messages[:-MAX_MESSAGES_PER_SESSION]
    return {
        "session_id": request.session_id,
        "intent": intent.value,
        "detected_goal": goal,
        "response": response_text,
        "matched": intent is not NLIntent.UNKNOWN,
        "confidence": 0.0 if intent is NLIntent.UNKNOWN else 1.0,
        "performed": False,
        "method": "keyword_catalogue",
        "language": request.language,
    }


@router.post("/suggestions")
def get_suggestions(request: SuggestionsRequest) -> dict[str, Any]:
    """Find up to five example requests in the selected language."""
    partial = _fold(request.partial_text)
    suggestions = [c for c in CATALOGUES[request.language].suggestions if partial in _fold(c)]
    return {
        "partial_text": request.partial_text,
        "suggestions": suggestions[:5],
        "language": request.language,
    }


@router.post("/protocol")
def get_protocol_from_structured(request: StructuredProtocolRequest) -> dict[str, Any]:
    """Preview structured settings for a canonical goal without starting a session."""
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
    """Read the caller’s retained conversation in complete request and reply pairs."""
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
    """Remove a conversation and release one slot for the caller."""
    with _LOCK:
        removed = _conversations.get(user_id, {}).pop(session_id, None)
    return {
        "session_id": session_id,
        "cleared": removed is not None,
        "messages_removed": len(removed) if removed else 0,
    }


@router.get("/intents")
def get_supported_intents(language: Language = "en") -> dict[str, Any]:
    """Return the selected catalogue’s keywords for each stable intent ID."""
    return {
        "intents": [
            {
                "id": intent.value,
                "keywords": CATALOGUES[language].intents.get(intent, ()),
            }
            for intent in NLIntent
        ]
    }


def erase_user_data(user_id: str) -> int:
    """Erase all process-memory natural-language conversations for ``user_id``."""
    with _LOCK:
        sessions = _conversations.pop(user_id, None)
    if sessions is None:
        return 0
    return sum(len(messages) for messages in sessions.values()) or 1
