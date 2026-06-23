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

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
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
    duration_min: int = Field(60, ge=10, le=120)
    include_visual: bool = True


class CognitiveScoreRequest(BaseModel):
    correct: int | None = None
    total: int | None = None
    time_s: float | None = None
    errors: int | None = None
    version: str | None = None
    word_count: int | None = None
    response_ms: float | None = None
    is_match: bool | None = None
    hits: int | None = None
    misses: int | None = None
    false_alarms: int | None = None
    n_level: int = 2
    contour_ok: bool = True
    numbers_present: bool = True
    numbers_order: bool = True
    numbers_position: bool = True
    hands_present: bool = True
    hands_correct_time: bool = True


class CognitiveTestRequest(BaseModel):
    test_type: str = "all"


@router.get("/protocol")
def get_protocol() -> Any:
    return GENUS_PROTOCOL


@router.get("/tests")
def list_tests() -> Any:
    return {"tests": [t.value for t in TestType]}


@router.post("/assess/pre")
def pre_assessment(
    req: CognitiveTestRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    battery = _get_battery()
    result = battery.score_digit_span(user_id, max_span=7, direction="forward")
    return {"phase": "pre", "user_id": user_id, "result": result}


@router.post("/assess/post")
def post_assessment(
    req: CognitiveTestRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    battery = _get_battery()
    result = battery.score_digit_span(user_id, max_span=7, direction="forward")
    return {"phase": "post", "user_id": user_id, "result": result}


@router.get("/results")
def get_results(user_id: str = Depends(get_current_user_id)) -> Any:
    battery = _get_battery()
    from dataclasses import asdict

    return [asdict(r) for r in battery.get_results(user_id)]


@router.post("/score/face-name")
def score_face_name(
    req: CognitiveScoreRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    b = _get_battery()
    return b.score_face_name(user_id, req.correct or 0, req.total or 8)


@router.post("/score/trail-making")
def score_trail_making(
    req: CognitiveScoreRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    b = _get_battery()
    return b.score_trail_making(user_id, req.time_s or 0.0, req.errors or 0, req.version or "A")


@router.post("/score/verbal-fluency")
def score_verbal_fluency(
    req: CognitiveScoreRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    b = _get_battery()
    return b.score_verbal_fluency(user_id, req.word_count or 0)


@router.post("/score/stroop")
def score_stroop(
    req: CognitiveScoreRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    b = _get_battery()
    return b.score_stroop(user_id, req.response_ms or 0.0, req.errors or 0)


@router.post("/score/n-back")
def score_n_back(
    req: CognitiveScoreRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    b = _get_battery()
    return b.score_n_back(
        user_id,
        req.hits or 0,
        req.misses or 0,
        req.false_alarms or 0,
        req.n_level,
        total_trials=req.total,
    )


@router.post("/score/clock-drawing")
def score_clock_drawing(
    req: CognitiveScoreRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    b = _get_battery()
    return b.score_clock_drawing(
        user_id,
        req.contour_ok,
        req.numbers_present,
        req.numbers_order,
        req.numbers_position,
        req.hands_present,
        req.hands_correct_time,
    )
