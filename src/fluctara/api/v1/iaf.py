# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — IAF
"""REST endpoints for IAF states and quick estimates."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from fastapi import APIRouter, HTTPException, Query

router = APIRouter(prefix="/api/v1/iaf", tags=["iaf"])


def _iaf_module() -> Any:
    from fluctara.protocols import iaf as iaf_mod

    return iaf_mod


def _state_payload(state: Any) -> dict[str, Any]:
    iaf_mod = _iaf_module()
    profile = iaf_mod.IAFProfile(
        iaf_hz=iaf_mod.POPULATION_IAF,
        confidence=0.5,
        source="reference",
    )
    target = iaf_mod.recommend(profile, state)
    return {
        "id": state.value,
        "label": state.value.replace("_", " "),
        "offset_hz": iaf_mod.STATE_OFFSETS[state],
        "frequency_hz": target.frequency_hz,
        "carrier_hz": target.carrier_hz,
        "duration_min": target.duration_min,
        "rationale": target.rationale,
    }


def _normalise_traits(traits: Sequence[str] | None, meditation_experience: bool) -> list[str]:
    items = [trait for trait in (traits or []) if trait]
    if meditation_experience:
        items.append("meditation_experienced")
    return items


def _state_enum(cognitive_state: str) -> Any:
    iaf_mod = _iaf_module()
    try:
        return iaf_mod.CognitiveState(cognitive_state)
    except ValueError as exc:
        raise HTTPException(400, f"Unknown cognitive state: {cognitive_state}") from exc


@router.get("/cognitive-states")
def cognitive_states() -> Any:
    """Return reference IAF target recommendations for every cognitive state."""
    iaf_mod = _iaf_module()
    items = [_state_payload(state) for state in iaf_mod.CognitiveState]
    return {"cognitive_states": items, "states": items, "count": len(items)}


@router.get("/quick-estimate")
def quick_estimate(
    age: int = Query(..., ge=0, le=200),
    meditation_experience: bool = False,
    meditation_experienced: bool = False,
    adhd: bool = False,
    cognitive_state: str = Query("relaxation"),
    traits: list[str] | None = Query(default=None),
) -> Any:
    """Estimate individual alpha frequency from age and traits and return a target."""
    iaf_mod = _iaf_module()
    trait_list = _normalise_traits(traits, meditation_experience or meditation_experienced)
    if adhd:
        trait_list.append("adhd")
    profile = iaf_mod.estimate_iaf(age, trait_list or None)
    state = _state_enum(cognitive_state)
    target = iaf_mod.recommend(profile, state)
    return {
        "age": age,
        "iaf_hz": profile.iaf_hz,
        "estimated_iaf_hz": profile.iaf_hz,
        "bands": profile.bands,
        "confidence": profile.confidence,
        "source": profile.source,
        "cognitive_state": state.value,
        "traits": trait_list,
        "recommendation": {
            "frequency_hz": target.frequency_hz,
            "state": target.state.value,
            "carrier_hz": target.carrier_hz,
            "duration_min": target.duration_min,
            "rationale": target.rationale,
        },
    }
