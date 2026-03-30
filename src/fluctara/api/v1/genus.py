# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — GENUS Protocol
"""REST endpoints for the GENUS (Gamma ENtrainment Using Sensory) protocol.

Named protocol wrapping 40 Hz gamma stimulation with cognitive battery
pre/post assessment. Based on MIT Picower Institute research.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from fluctara.clinical.cognitive_battery import CognitiveBattery, TestType

router = APIRouter(prefix="/api/v1/genus", tags=["genus"])

_battery: CognitiveBattery | None = None


def _get_battery() -> CognitiveBattery:
    global _battery
    if _battery is None:
        _battery = CognitiveBattery()
    return _battery


GENUS_PROTOCOL = {
    "id": "genus_40hz",
    "name": "GENUS — Gamma Entrainment Using Sensory Stimulation",
    "frequency_hz": 40.0,
    "duration_min": 60,
    "modality": "audio_visual",
    "description": "40 Hz gamma stimulation protocol based on MIT Picower Institute research. "
    "Combined audio + visual flicker at 40 Hz to promote gamma oscillations.",
    "contraindications": ["epilepsy", "photosensitive_seizures", "pacemaker"],
    "research_refs": [
        "Iaccarino et al. (2016) Nature 540:230-235",
        "Martorell et al. (2019) Cell 177:256-271",
        "Chan et al. (2021) J Neurosci 41:5764-5778",
    ],
}


class GenusSessionRequest(BaseModel):
    user_id: str = "default"
    duration_min: int = Field(60, ge=10, le=120)
    include_visual: bool = True


class CognitiveTestRequest(BaseModel):
    user_id: str = "default"
    test_type: str = "all"


@router.get("/protocol")
def get_protocol() -> Any:
    return GENUS_PROTOCOL


@router.get("/tests")
def list_tests() -> Any:
    return {"tests": [t.value for t in TestType]}


@router.post("/assess/pre")
def pre_assessment(req: CognitiveTestRequest) -> Any:
    battery = _get_battery()
    result = battery.score_digit_span(req.user_id, forward=[5, 8, 2], backward=[3, 7])
    return {"phase": "pre", "user_id": req.user_id, "result": result}


@router.post("/assess/post")
def post_assessment(req: CognitiveTestRequest) -> Any:
    battery = _get_battery()
    result = battery.score_digit_span(req.user_id, forward=[5, 8, 2], backward=[3, 7])
    return {"phase": "post", "user_id": req.user_id, "result": result}


@router.get("/results/{user_id}")
def get_results(user_id: str) -> Any:
    battery = _get_battery()
    from dataclasses import asdict

    return [asdict(r) for r in battery.get_results(user_id)]
