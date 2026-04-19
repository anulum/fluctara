# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Individual Alpha Frequency (CCW parity)
"""CCW `/iaf/*` endpoints backed by `fluctara.protocols.iaf`."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

router = APIRouter(prefix="/api/v1/iaf", tags=["iaf"])


COGNITIVE_STATES: list[dict[str, Any]] = [
    {
        "id": "low_alpha",
        "iaf_range": [7.5, 9.0],
        "description": "Lower-than-population IAF — fatigue, anxiety, ADHD correlates.",
        "recommended_band_hz": [7.0, 9.0],
    },
    {
        "id": "mid_alpha",
        "iaf_range": [9.0, 10.5],
        "description": "Population baseline — relaxed wakefulness.",
        "recommended_band_hz": [8.5, 10.5],
    },
    {
        "id": "high_alpha",
        "iaf_range": [10.5, 13.0],
        "description": (
            "Higher-than-population IAF — meditators, athletes, "
            "high cognitive performers."
        ),
        "recommended_band_hz": [10.0, 12.5],
    },
]


@router.get("/cognitive-states")
async def cognitive_states() -> dict[str, Any]:
    """Three canonical cognitive states keyed to IAF ranges."""
    return {"states": COGNITIVE_STATES, "population_iaf_hz": 10.0}


@router.get("/quick-estimate")
async def quick_estimate(
    age: int = 30,
    meditation_experienced: bool = False,
    athlete: bool = False,
    anxiety_prone: bool = False,
    adhd: bool = False,
    high_cognitive: bool = False,
) -> dict[str, Any]:
    """Quick IAF estimate without requiring EEG.

    Uses the population IAF with age decline (Grandy et al. 2013) and the
    trait adjustments from `fluctara.protocols.iaf`.
    """
    from fluctara.protocols.iaf import AGE_DECLINE, POPULATION_IAF, TRAIT_ADJUSTMENTS

    iaf = POPULATION_IAF
    if age > 20:
        iaf -= (age - 20) * AGE_DECLINE
    if meditation_experienced:
        iaf += TRAIT_ADJUSTMENTS["meditation_experienced"]
    if athlete:
        iaf += TRAIT_ADJUSTMENTS["athlete"]
    if anxiety_prone:
        iaf += TRAIT_ADJUSTMENTS["anxiety_prone"]
    if adhd:
        iaf += TRAIT_ADJUSTMENTS["adhd"]
    if high_cognitive:
        iaf += TRAIT_ADJUSTMENTS["high_cognitive"]
    iaf = max(7.5, min(13.0, iaf))
    return {
        "estimated_iaf_hz": round(iaf, 3),
        "age": age,
        "adjustments_applied": {
            "meditation_experienced": meditation_experienced,
            "athlete": athlete,
            "anxiety_prone": anxiety_prone,
            "adhd": adhd,
            "high_cognitive": high_cognitive,
        },
        "confidence": "low_no_eeg",
        "recommendation": (
            "Run a resting-EEG scan for a high-confidence IAF — this estimate "
            "is a starting point only."
        ),
    }
