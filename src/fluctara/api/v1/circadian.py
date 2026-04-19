# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Circadian (CCW parity)
"""Circadian chronotype + MEQ endpoints mirroring CCW `/circadian/*`."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

router = APIRouter(prefix="/api/v1/circadian", tags=["circadian"])


CHRONOTYPES: list[dict[str, Any]] = [
    {"id": "definite_morning", "meq_min": 70, "meq_max": 86, "label": "Definitely morning type"},
    {"id": "moderate_morning", "meq_min": 59, "meq_max": 69, "label": "Moderately morning type"},
    {"id": "intermediate", "meq_min": 42, "meq_max": 58, "label": "Intermediate"},
    {"id": "moderate_evening", "meq_min": 31, "meq_max": 41, "label": "Moderately evening type"},
    {"id": "definite_evening", "meq_min": 16, "meq_max": 30, "label": "Definitely evening type"},
]


# Minimal MEQ question set — the 19-item Horne & Östberg (1976) short form
# is public-domain; we ship the 5-item Adan+Almirall abbreviated version
# for bandwidth. Full MEQ-19 can be layered on top if needed.
MEQ_QUESTIONS: list[dict[str, Any]] = [
    {
        "id": 1,
        "prompt": "What time would you get up if entirely free?",
        "options": [
            {"value": 5, "label": "05:00–06:30"},
            {"value": 4, "label": "06:30–07:45"},
            {"value": 3, "label": "07:45–09:45"},
            {"value": 2, "label": "09:45–11:00"},
            {"value": 1, "label": "11:00–12:00"},
        ],
    },
    {
        "id": 2,
        "prompt": "How alert do you feel during the first half hour after waking?",
        "options": [
            {"value": 1, "label": "Not at all alert"},
            {"value": 2, "label": "Slightly alert"},
            {"value": 3, "label": "Fairly alert"},
            {"value": 4, "label": "Very alert"},
        ],
    },
    {
        "id": 3,
        "prompt": "At what time do you feel tired and needing sleep?",
        "options": [
            {"value": 5, "label": "20:00–21:00"},
            {"value": 4, "label": "21:00–22:15"},
            {"value": 3, "label": "22:15–00:30"},
            {"value": 2, "label": "00:30–01:45"},
            {"value": 1, "label": "01:45–03:00"},
        ],
    },
    {
        "id": 4,
        "prompt": "At what time do you feel at your best?",
        "options": [
            {"value": 5, "label": "05:00–08:00"},
            {"value": 4, "label": "08:00–10:00"},
            {"value": 3, "label": "10:00–17:00"},
            {"value": 2, "label": "17:00–22:00"},
            {"value": 1, "label": "22:00–05:00"},
        ],
    },
    {
        "id": 5,
        "prompt": "Which type do you consider yourself to be?",
        "options": [
            {"value": 6, "label": "Definitely a morning type"},
            {"value": 4, "label": "More morning than evening"},
            {"value": 2, "label": "More evening than morning"},
            {"value": 0, "label": "Definitely an evening type"},
        ],
    },
]


CIRCADIAN_PHASES: list[dict[str, Any]] = [
    {
        "id": "sleep",
        "clock_range": "23:00–06:00",
        "dlmo_offset_h": -1.5,
        "description": "Core sleep window, melatonin peak.",
    },
    {
        "id": "morning_alert",
        "clock_range": "06:00–10:00",
        "dlmo_offset_h": 6.5,
        "description": "Cortisol awakening response, rising body temperature.",
    },
    {
        "id": "peak_cognition",
        "clock_range": "10:00–12:00",
        "dlmo_offset_h": 10.5,
        "description": "Peak working memory and analytical performance.",
    },
    {
        "id": "post_lunch_dip",
        "clock_range": "13:00–15:00",
        "dlmo_offset_h": 13.0,
        "description": "Ultradian dip, reduced vigilance.",
    },
    {
        "id": "peak_physical",
        "clock_range": "15:00–18:00",
        "dlmo_offset_h": 15.5,
        "description": "Peak physical performance, reaction time.",
    },
    {
        "id": "evening_wind_down",
        "clock_range": "18:00–22:00",
        "dlmo_offset_h": 18.5,
        "description": "Melatonin ramp-up, parasympathetic shift.",
    },
    {
        "id": "pre_sleep",
        "clock_range": "22:00–23:00",
        "dlmo_offset_h": 22.0,
        "description": "DLMO window, sleep onset preparation.",
    },
]


@router.get("/chronotypes")
async def chronotypes() -> dict[str, Any]:
    """List every supported chronotype with its MEQ cut-off range."""
    return {"chronotypes": CHRONOTYPES, "scale": "Horne-Ostberg MEQ"}


@router.get("/meq-questions")
async def meq_questions() -> dict[str, Any]:
    """Abbreviated 5-item MEQ question set (Adan & Almirall 1991)."""
    return {"questions": MEQ_QUESTIONS, "max_score": 25, "reference": "Adan 1991"}


@router.get("/phases")
async def phases() -> dict[str, Any]:
    """Seven canonical circadian phases keyed to DLMO offsets."""
    return {"phases": CIRCADIAN_PHASES}
