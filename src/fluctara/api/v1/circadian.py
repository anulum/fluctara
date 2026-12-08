# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Circadian
"""REST endpoints for chronotypes, MEQ prompts, and circadian phases."""

from __future__ import annotations

import math
from types import ModuleType
from typing import Any

from fastapi import APIRouter

router = APIRouter(prefix="/api/v1/circadian", tags=["circadian"])

_CHRONOTYPE_ORDER = (
    "definite_morning",
    "moderate_morning",
    "neither",
    "moderate_evening",
    "definite_evening",
)

_MEQ_PROMPTS: tuple[dict[str, Any], ...] = (
    {
        "id": "wake_preference",
        "prompt": "When would you prefer to wake if left alone?",
        "topic": "wake timing",
    },
    {
        "id": "sleep_preference",
        "prompt": "When would you prefer to fall asleep if left alone?",
        "topic": "sleep timing",
    },
    {
        "id": "alertness_peak",
        "prompt": "At what time of day do you feel most alert?",
        "topic": "alertness",
    },
    {
        "id": "exercise_time",
        "prompt": "When do you feel strongest for physical effort?",
        "topic": "energy",
    },
    {
        "id": "mental_work",
        "prompt": "When is mentally demanding work easiest?",
        "topic": "focus",
    },
    {
        "id": "bedtime_delay",
        "prompt": "How quickly do you get sleepy after a late evening?",
        "topic": "sleep pressure",
    },
    {
        "id": "morning_sluggishness",
        "prompt": "How difficult is waking early on a free day?",
        "topic": "morning inertia",
    },
    {
        "id": "meal_timing",
        "prompt": "When do you prefer your main meal?",
        "topic": "daily timing",
    },
    {
        "id": "class_start",
        "prompt": "Which class or meeting time feels natural?",
        "topic": "schedule",
    },
    {
        "id": "temperature_preference",
        "prompt": "Do you prefer cooler mornings or warmer evenings?",
        "topic": "environment",
    },
    {
        "id": "social_peak",
        "prompt": "When do social activities feel easiest?",
        "topic": "social timing",
    },
    {
        "id": "reading_time",
        "prompt": "When is quiet reading most pleasant?",
        "topic": "calm focus",
    },
    {
        "id": "creative_time",
        "prompt": "When do ideas flow most easily?",
        "topic": "creativity",
    },
    {
        "id": "difficult_task",
        "prompt": "When do you handle difficult tasks best?",
        "topic": "work capacity",
    },
    {
        "id": "wake_after_alarm",
        "prompt": "How quickly do you feel fully awake after an alarm?",
        "topic": "sleep inertia",
    },
    {
        "id": "late_night_alertness",
        "prompt": "How alert are you late at night?",
        "topic": "evening alertness",
    },
    {
        "id": "weekend_shift",
        "prompt": "How much later do you drift on free days?",
        "topic": "free-day drift",
    },
    {
        "id": "light_preference",
        "prompt": "Do you prefer early daylight or later light exposure?",
        "topic": "light timing",
    },
    {
        "id": "quiet_evening",
        "prompt": "Do you prefer a quiet evening or a structured morning?",
        "topic": "daily rhythm",
    },
)

_PHASE_DESCRIPTIONS = {
    "wake_transition": "First hour after waking, with gentle activation.",
    "wake_maintenance": "Daytime maintenance window for alert work.",
    "post_lunch_dip": "Midday dip, best for lighter tasks.",
    "evening_peak": "Late-day peak for focused output.",
    "sleep_pressure": "Rising sleep pressure before bedtime.",
    "sleep_onset": "Preparation for sleep and wind-down.",
    "deep_sleep": "Low-frequency recovery window.",
    "rem_dominant": "Dream-rich sleep window with mixed rhythms.",
}


def _chronotype_module() -> ModuleType:
    from fluctara.protocols import chronotype as chronotype_mod

    return chronotype_mod


def _profile_payload(profile: Any) -> dict[str, Any]:
    return {
        "meq_score": profile.meq_score,
        "chronotype": profile.chronotype.value,
        "wake_hour": profile.wake_hour,
        "sleep_hour": profile.sleep_hour,
        "tau": profile.tau,
    }


def _profile_from_meq(score: float) -> dict[str, Any]:
    if not math.isfinite(score):
        raise ValueError("MEQ score must be finite")
    if score < 16 or score > 86:
        raise ValueError("MEQ score out of range")
    chrono = _chronotype_module()
    profile = chrono.profile_from_meq(score)
    return _profile_payload(profile)


def classify_meq_score(score: float | int | None) -> dict[str, Any]:
    """Classify a numeric Morningness-Eveningness Questionnaire score into a profile."""
    if score is None:
        raise ValueError("MEQ score is required")
    if isinstance(score, bool):
        raise ValueError("MEQ score must be numeric")
    return _profile_from_meq(float(score))


def phase_for_hour(hour: float | int | None) -> dict[str, Any]:
    """Estimate circadian phase, alertness, sleep pressure, and frequencies for ``hour``."""
    if hour is None:
        raise ValueError("Hour is required")
    if isinstance(hour, bool):
        raise ValueError("Hour must be numeric")
    numeric = float(hour)
    if not math.isfinite(numeric):
        raise ValueError("Hour must be finite")
    if numeric < 0 or numeric >= 24:
        raise ValueError("Hour must be within a 24-hour day")
    chrono = _chronotype_module()
    profile = chrono.profile_from_meq(51)
    state = chrono.estimate_state(profile, numeric)
    freqs = chrono.get_frequencies(state.phase)
    return {
        "hour": numeric,
        "phase": state.phase.value,
        "alertness": state.alertness,
        "sleep_pressure": state.sleep_pressure,
        "frequencies": freqs,
    }


def _chronotypes() -> list[dict[str, Any]]:
    chrono = _chronotype_module()
    items = []
    for lo, hi, ct in chrono.MEQ_RANGES:
        midpoint = (lo + hi) / 2
        profile = chrono.profile_from_meq(midpoint)
        items.append(
            {
                "chronotype": ct.value,
                "meq_range": [lo, hi],
                "sample_meq": midpoint,
                "wake_hour": profile.wake_hour,
                "sleep_hour": profile.sleep_hour,
                "tau": profile.tau,
                "description": _PHASE_DESCRIPTIONS[
                    chrono.estimate_state(profile, profile.wake_hour).phase.value
                ],
            }
        )
    return items


def _meq_questions() -> list[dict[str, Any]]:
    questions = []
    for index, item in enumerate(_MEQ_PROMPTS, start=1):
        questions.append(
            {
                "question_id": index,
                "id": item["id"],
                "prompt": item["prompt"],
                "topic": item["topic"],
                "scale": [1, 2, 3, 4, 5],
            }
        )
    return questions


def _phases() -> list[dict[str, Any]]:
    chrono = _chronotype_module()
    phases = []
    for phase in chrono.CircadianPhase:
        primary, carrier, additional = chrono.PHASE_FREQUENCIES[phase]
        phases.append(
            {
                "phase": phase.value,
                "primary_hz": primary,
                "carrier_hz": carrier,
                "additional_hz": additional,
                "description": _PHASE_DESCRIPTIONS[phase.value],
            }
        )
    return phases


@router.get("/chronotypes")
def chronotypes() -> Any:
    """List reference MEQ chronotype ranges and sample wake/sleep schedules."""
    items = _chronotypes()
    return {"chronotypes": items, "count": len(items)}


@router.get("/meq-questions")
def meq_questions() -> Any:
    """List the 19 Morningness-Eveningness Questionnaire prompt items."""
    items = _meq_questions()
    return {"questions": items, "count": len(items)}


@router.get("/phases")
def phases() -> Any:
    """List the eight circadian phases with frequency recommendations and descriptions."""
    items = _phases()
    return {"phases": items, "count": len(items)}
