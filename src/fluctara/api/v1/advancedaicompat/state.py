# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Advanced AI Compat: In-Memory State & Biorhythm Helpers
"""In-memory state stores and closed-form biorhythm helpers.

Biorhythm calculations are deterministic closed-form sinusoids.
No external LLM or third-party AI provider is used.
"""

from __future__ import annotations

import math
from datetime import date
from threading import RLock
from typing import TYPE_CHECKING, Any, TypedDict

from .models import AIModelProvider

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

# ── In-memory stores ─────────────────────────────────────────────────────────


class _SessionOutcome(TypedDict):
    """One reported result, with readings removable on consent withdrawal."""

    goal: str
    protocol: str
    effectiveness: float
    duration: int
    biometrics: dict[str, Any] | None


_LOCK = RLock()
_birth_dates: dict[str, date] = {}
_session_outcomes: dict[str, list[_SessionOutcome]] = {}
_user_patterns: dict[str, dict[str, Any]] = {}
_chat_history: dict[str, list[dict[str, Any]]] = {}
_config: dict[str, Any] = {"provider": AIModelProvider.OPENAI.value}


def forget_outcome_biometrics(user_id: str, db: Session) -> int:
    """Remove the readings from ``user_id``'s recorded session outcomes; returns how many.

    The outcome itself (goal, protocol, rating, duration) is the caller's report and stays.
    The outcomes live in process memory, so ``db`` is not needed.
    """
    del db
    cleared = 0
    with _LOCK:
        for entry in _session_outcomes.get(user_id, []):
            if entry.get("biometrics"):
                entry["biometrics"] = None
                cleared += 1
    return cleared


# ── Biorhythm cycle periods (days) ────────────────────────────────────────────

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


def _apply_stress_adjustments(
    protocol: dict[str, Any],
    stress_index: float | None,
) -> list[dict[str, Any]]:
    if not (stress_index and stress_index > 70):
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


def _apply_hrv_adjustments(
    protocol: dict[str, Any],
    hrv_rmssd: float | None,
) -> list[dict[str, Any]]:
    if not (hrv_rmssd and hrv_rmssd < 25):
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


# ── Coaching style data ───────────────────────────────────────────────────────

_STYLE_DESCRIPTIONS: dict[str, str] = {
    "encouraging": "Motivational and supportive, celebrates progress",
    "analytical": "Data-driven, explains the science behind recommendations",
    "meditative": "Calm and mindful, speaks with peaceful wisdom",
    "scientific": "Evidence-based, references neuroscience research",
    "holistic": "Considers mind, body, and spirit integration",
}

_STYLE_REPLIES: dict[str, str] = {
    "encouraging": "You are doing great. Let us take the next step together.",
    "analytical": "Your reported state suggests a specific protocol family.",
    "meditative": "Take a slow breath. Be present with this moment.",
    "scientific": "Neuroscience evidence supports a targeted approach here.",
    "holistic": "Let us consider mind, body, and spirit in balance.",
}

_SUGGESTIONS_BY_MOOD: dict[str, list[str]] = {
    "stressed": ["relaxation", "stress_relief"],
    "tired": ["sleep", "recovery"],
    "low": ["meditation", "relaxation"],
    "positive": ["focus", "creativity"],
    "neutral": ["meditation", "focus"],
}


def erase_user_data(user_id: str) -> int:
    """Erase ``user_id``'s birth date, session outcomes, learned patterns, and chat history."""
    removed = 0
    with _LOCK:
        if _birth_dates.pop(user_id, None) is not None:
            removed += 1
        outcomes = _session_outcomes.pop(user_id, None)
        if outcomes is not None:
            removed += len(outcomes) or 1
        if _user_patterns.pop(user_id, None) is not None:
            removed += 1
        chat = _chat_history.pop(user_id, None)
        if chat is not None:
            removed += len(chat) or 1
    return removed
