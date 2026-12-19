# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Therapy session, profile and exercise records
"""Therapy session, profile and exercise records."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class TherapyFramework(StrEnum):
    """Therapeutic approach a session's scripted replies and exercises follow."""

    CBT = "cbt"
    ACT = "act"
    DBT = "dbt"
    MI = "mi"
    MBCT = "mbct"
    SOLUTION_FOCUSED = "solution_focused"


class EmotionalState(StrEnum):
    """Coarse emotional state used to narrow exercise recommendations."""

    VERY_LOW = "very_low"
    LOW = "low"
    NEUTRAL = "neutral"
    GOOD = "good"
    EXCELLENT = "excellent"


class ConversationPhase(StrEnum):
    """Stage of a scripted session; each message advances one stage."""

    GREETING = "greeting"
    CHECK_IN = "check_in"
    EXPLORATION = "exploration"
    INTERVENTION = "intervention"
    SKILL_PRACTICE = "skill_practice"
    REFLECTION = "reflection"
    CLOSING = "closing"


class CrisisLevel(StrEnum):
    """Crisis level recorded on a session."""

    NONE = "none"
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    CRITICAL = "critical"


@dataclass
class TherapyMessage:
    """One message in a session."""

    id: str
    session_id: str
    role: str
    content: str
    timestamp: str
    emotional_tone: str = "neutral"
    detected_distortions: list[str] = field(default_factory=list)


@dataclass
class TherapySession:
    """One scripted session with its messages and recorded tones."""

    id: str
    user_id: str
    framework: str
    phase: str
    started_at: str
    ended_at: str | None
    messages: list[TherapyMessage] = field(default_factory=list)
    emotional_trajectory: list[str] = field(default_factory=list)
    crisis_level: str = CrisisLevel.NONE
    interventions_used: list[str] = field(default_factory=list)


@dataclass
class UserTherapyProfile:
    """An account's therapy preferences, goals and mood entries."""

    user_id: str
    preferred_framework: str = TherapyFramework.CBT
    presenting_concerns: list[str] = field(default_factory=list)
    goals: list[str] = field(default_factory=list)
    strengths: list[str] = field(default_factory=list)
    coping_strategies: list[str] = field(default_factory=list)
    session_count: int = 0
    mood_entries: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class TherapeuticExercise:
    """A guided exercise drawn from a therapeutic approach."""

    id: str
    name: str
    description: str
    framework: str
    category: str
    steps: list[str]
    duration_minutes: int
