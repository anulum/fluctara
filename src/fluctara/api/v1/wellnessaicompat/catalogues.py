# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wellness AI Compat: Static Catalogues
"""Static data tables for the wellness-ai compat router.

All weights and intervention data match the CCW standalone
``add_phase35_endpoints.py`` implementation exactly.
"""

from __future__ import annotations

from typing import Any

_SUPPORTED_METRICS: set[str] = {
    "mood",
    "stress",
    "energy",
    "focus",
    "sleep_quality",
    "anxiety",
    "happiness",
    "productivity",
}

_PREDICTION_WEIGHTS: dict[str, dict[str, float]] = {
    "mood": {
        "sleep_quality": 0.3,
        "stress_level": -0.4,
        "exercise": 0.2,
        "social_interaction": 0.25,
        "previous_mood": 0.6,
    },
    "stress": {
        "sleep_quality": -0.35,
        "workload": 0.5,
        "exercise": -0.3,
        "meditation_time": -0.4,
        "previous_stress": 0.7,
    },
    "sleep_quality": {
        "stress_level": -0.4,
        "caffeine": -0.3,
        "exercise": 0.35,
        "screen_time": -0.25,
        "previous_sleep": 0.6,
    },
    "energy": {
        "sleep_quality": 0.45,
        "nutrition_quality": 0.3,
        "exercise": 0.35,
        "stress_level": -0.3,
        "previous_energy": 0.5,
    },
    "focus": {
        "sleep_quality": 0.4,
        "stress_level": -0.35,
        "meditation_time": 0.3,
        "breaks_taken": 0.2,
        "previous_focus": 0.55,
    },
}

_RISK_WEIGHTS: dict[str, dict[str, float]] = {
    "burnout": {
        "work_hours": 0.4,
        "stress_level": 0.35,
        "sleep_deficit": 0.3,
        "recovery_time": -0.25,
        "social_isolation": 0.2,
    },
    "relapse": {
        "trigger_exposure": 0.45,
        "coping_skills_used": -0.4,
        "support_system": -0.3,
        "stress_level": 0.35,
        "mood_stability": -0.4,
    },
    "crisis": {
        "distress_level": 0.5,
        "hopelessness": 0.45,
        "social_support": -0.4,
        "coping_ability": -0.35,
    },
}

_INTERVENTION_LIBRARY: dict[str, list[dict[str, Any]]] = {
    "breathing": [
        {"name": "Box Breathing", "duration_min": 5, "goals": ["reduce_stress", "reduce_anxiety"]},
        {
            "name": "4-7-8 Breathing",
            "duration_min": 3,
            "goals": ["reduce_anxiety", "sleep_better"],
        },
    ],
    "movement": [
        {"name": "Walking Break", "duration_min": 10, "goals": ["boost_energy", "improve_mood"]},
        {"name": "Stretching", "duration_min": 5, "goals": ["reduce_stress", "boost_energy"]},
    ],
    "mindfulness": [
        {"name": "Body Scan", "duration_min": 10, "goals": ["reduce_stress", "improve_mood"]},
        {
            "name": "Guided Meditation",
            "duration_min": 15,
            "goals": ["reduce_anxiety", "build_resilience"],
        },
    ],
    "connection": [
        {
            "name": "Call a Friend",
            "duration_min": 15,
            "goals": ["improve_mood", "improve_relationships"],
        },
    ],
}
