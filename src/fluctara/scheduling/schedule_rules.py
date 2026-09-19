# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Transparent audio schedule rules
"""Named, switchable planning heuristics; no therapeutic or clinical inference."""

from __future__ import annotations

from typing import Any

RULES: dict[str, str] = {
    "quiet_hours": "Your own quiet-hours preference; sessions overlapping it are omitted.",
    "wind_down": "Your usual sleep time; a wind-down slot ends before it.",
    "focus": "Your usual wake time and optional MEQ preference; this only places a focus slot.",
    "hrv_caution": "Optional personal HRV trend; a marked decline shortens slots, not a diagnosis.",
    "rhr_caution": (
        "Optional personal resting-heart-rate trend; a marked rise shortens slots, not a diagnosis."
    ),
    "activity_caution": (
        "Optional recent step counts; high activity shortens slots, not a diagnosis."
    ),
}

DEFAULT_RULES: dict[str, bool] = {
    "quiet_hours": True,
    "wind_down": True,
    "focus": True,
    "hrv_caution": False,
    "rhr_caution": False,
    "activity_caution": False,
}


def applied_rules(enabled: dict[str, bool], signals: dict[str, Any]) -> list[dict[str, Any]]:
    """Describe the rules in a plan, including ones not applied for lack of data."""
    return [
        {
            "id": name,
            "enabled": enabled[name],
            "basis": basis,
            "applied": enabled[name] and signals.get(name, True) is not None,
        }
        for name, basis in RULES.items()
    ]
