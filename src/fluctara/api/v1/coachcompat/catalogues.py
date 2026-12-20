# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Coach Compat: Static Catalogues
"""Goal and protocol catalogues with frequency band assignments.

Goal/protocol catalogues and frequency band assignment — matches the standalone
``ai_brain_coach_engine`` contracts exactly.
"""

from __future__ import annotations

from typing import Any

_GOALS: dict[str, dict[str, Any]] = {
    "relaxation": {
        "goal": "relaxation",
        "band": "alpha",
        "frequency_range_hz": [8.0, 12.0],
        "friendly_description": "Unwind and release tension",
    },
    "focus": {
        "goal": "focus",
        "band": "beta",
        "frequency_range_hz": [13.0, 20.0],
        "friendly_description": "Sharpen concentration and mental clarity",
    },
    "sleep": {
        "goal": "sleep",
        "band": "delta",
        "frequency_range_hz": [0.5, 4.0],
        "friendly_description": "Prepare for deep, restorative sleep",
    },
    "meditation": {
        "goal": "meditation",
        "band": "theta",
        "frequency_range_hz": [4.0, 8.0],
        "friendly_description": "Deepen mindfulness practice",
    },
    "creativity": {
        "goal": "creativity",
        "band": "theta-alpha",
        "frequency_range_hz": [6.0, 10.0],
        "friendly_description": "Unlock creative inspiration",
    },
    "energy": {
        "goal": "energy",
        "band": "beta",
        "frequency_range_hz": [15.0, 25.0],
        "friendly_description": "Boost alertness and vitality",
    },
    "stress_relief": {
        "goal": "stress_relief",
        "band": "alpha",
        "frequency_range_hz": [9.0, 11.0],
        "friendly_description": "Rapid anxiety and stress reduction",
    },
    "cognitive_enhancement": {
        "goal": "cognitive_enhancement",
        "band": "gamma",
        "frequency_range_hz": [30.0, 50.0],
        "friendly_description": "Enhance memory and cognition",
    },
    "gamma_stimulation": {
        "goal": "gamma_stimulation",
        "band": "gamma",
        "frequency_range_hz": [38.0, 42.0],
        "friendly_description": "Clinical 40Hz protocol",
    },
}

_PROTOCOLS: list[dict[str, Any]] = [
    {"protocol_id": "alpha_relax", "frequency_hz": 10.0, "goal": "relaxation"},
    {"protocol_id": "deep_focus", "frequency_hz": 15.0, "goal": "focus"},
    {"protocol_id": "delta_sleep", "frequency_hz": 2.0, "goal": "sleep"},
    {"protocol_id": "theta_meditation", "frequency_hz": 6.0, "goal": "meditation"},
    {"protocol_id": "creative_flow", "frequency_hz": 7.5, "goal": "creativity"},
    {"protocol_id": "beta_energy", "frequency_hz": 18.0, "goal": "energy"},
    {"protocol_id": "calm_alpha", "frequency_hz": 10.5, "goal": "stress_relief"},
    {"protocol_id": "gamma_40hz", "frequency_hz": 40.0, "goal": "gamma_stimulation"},
    {"protocol_id": "cognitive_peak", "frequency_hz": 35.0, "goal": "cognitive_enhancement"},
]

_BAND_RANGES: tuple[tuple[str, float, float], ...] = (
    ("delta", 0.5, 4.0),
    ("theta", 4.0, 8.0),
    ("alpha", 8.0, 13.0),
    ("beta", 13.0, 30.0),
    ("gamma", 30.0, 100.0),
)


def _band_for_hz(hz: float) -> str:
    for name, lo, hi in _BAND_RANGES:
        if lo <= hz < hi:
            return name
    return "gamma" if hz >= 30.0 else "delta"
