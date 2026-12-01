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

Authorisation (lead first)
--------------------------
Every route runs behind the global ``AuthMiddleware`` (anonymous ⇒ 401). The
static ``/protocol`` and ``/tests`` catalogues hold no per-user state; the
assessment and per-test scoring routes bind the subject from the bearer token
(``get_current_user_id``) and never a client-supplied id, so results are always
attributed to — and read back by — the caller (no IDOR). The shared in-memory
``CognitiveBattery`` accumulates each caller's results under their own token id.

Assessments
-----------
``/assess/pre`` and ``/assess/post`` score the test named by ``test_type`` with that
test's own scorer and the inputs the caller measured; an unknown type or a missing
input is refused (422), and the answer names the type it scored. Results stay in
process memory: persisting cognitive screening results waits for the GDPR Art. 9
decision. Earlier versions ignored ``test_type`` and recorded a
forward digit span of 7 for every assessment.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.clinical.cognitive_battery import CognitiveBattery, TestResult, TestType

router = APIRouter(prefix="/api/v1/genus", tags=["genus"])

_battery: CognitiveBattery | None = None


def _get_battery() -> CognitiveBattery:
    global _battery
    if _battery is None:
        _battery = CognitiveBattery()
    return _battery


def erase_user_data(user_id: str) -> int:
    """Remove the account's cached cognitive scores without initialising the battery."""
    return _battery.erase_user(user_id) if _battery is not None else 0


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
    model_config = ConfigDict(allow_inf_nan=False)
    correct: int | None = None
    total: int | None = None
    time_s: float | None = None
    errors: int | None = None
    version: str | None = None
    word_count: int | None = None
    congruent_time_s: float | None = None
    incongruent_time_s: float | None = None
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


class CognitiveAssessmentRequest(BaseModel):
    """One administered test: its type and the inputs that test's scorer reads.

    Every input is optional here; :data:`ASSESSMENT_INPUTS` names the ones each type
    requires, and a missing one is refused rather than defaulted.
    """

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    test_type: TestType
    correct: int | None = Field(None, ge=0)
    total: int | None = Field(None, ge=1)
    max_span: int | None = Field(None, ge=0, le=20)
    time_s: float | None = Field(None, ge=0.0)
    errors: int | None = Field(None, ge=0)
    word_count: int | None = Field(None, ge=0)
    duration_s: float | None = Field(None, gt=0.0)
    congruent_time_s: float | None = Field(None, ge=0.0)
    incongruent_time_s: float | None = Field(None, ge=0.0)
    hits: int | None = Field(None, ge=0)
    misses: int | None = Field(None, ge=0)
    false_alarms: int | None = Field(None, ge=0)
    n_level: int | None = Field(None, ge=1, le=9)
    contour_ok: bool | None = None
    numbers_present: bool | None = None
    numbers_order: bool | None = None
    numbers_position: bool | None = None
    hands_present: bool | None = None
    hands_correct_time: bool | None = None
    word_recall_errors: int | None = Field(None, ge=0)
    naming_errors: int | None = Field(None, ge=0)
    command_errors: int | None = Field(None, ge=0)
    constructional_errors: int | None = Field(None, ge=0)
    ideational_errors: int | None = Field(None, ge=0)
    orientation_errors: int | None = Field(None, ge=0)
    word_recognition_errors: int | None = Field(None, ge=0)
    memory: float | None = Field(None, ge=0.0, le=3.0)
    orientation: float | None = Field(None, ge=0.0, le=3.0)
    judgment: float | None = Field(None, ge=0.0, le=3.0)
    community: float | None = Field(None, ge=0.0, le=3.0)
    home_hobbies: float | None = Field(None, ge=0.0, le=3.0)
    personal_care: float | None = Field(None, ge=0.0, le=3.0)


_CLOCK_CRITERIA = (
    "contour_ok",
    "numbers_present",
    "numbers_order",
    "numbers_position",
    "hands_present",
    "hands_correct_time",
)
_ADAS_SUBTESTS = (
    "word_recall_errors",
    "naming_errors",
    "command_errors",
    "constructional_errors",
    "ideational_errors",
    "orientation_errors",
    "word_recognition_errors",
)
_CDR_DOMAINS = ("memory", "orientation", "judgment", "community", "home_hobbies", "personal_care")

ASSESSMENT_INPUTS: dict[TestType, tuple[str, ...]] = {
    TestType.FACE_NAME: ("correct",),
    TestType.DIGIT_SPAN_FORWARD: ("max_span",),
    TestType.DIGIT_SPAN_BACKWARD: ("max_span",),
    TestType.TRAIL_MAKING_A: ("time_s",),
    TestType.TRAIL_MAKING_B: ("time_s",),
    TestType.VERBAL_FLUENCY: ("word_count",),
    TestType.STROOP: ("congruent_time_s", "incongruent_time_s"),
    TestType.N_BACK: ("hits", "misses", "false_alarms"),
    TestType.CLOCK_DRAWING: _CLOCK_CRITERIA,
    TestType.ADAS_COG: _ADAS_SUBTESTS,
    TestType.CDR_SB: _CDR_DOMAINS,
}
"""Inputs each test type requires before its scorer runs (others take their usual defaults)."""

_Scorer = Callable[[CognitiveBattery, str, CognitiveAssessmentRequest], TestResult]


def _inputs(req: CognitiveAssessmentRequest, names: tuple[str, ...]) -> list[Any]:
    """The request's values of ``names``, in order."""
    return [getattr(req, name) for name in names]


_SCORERS: dict[TestType, _Scorer] = {
    TestType.FACE_NAME: lambda b, u, r: b.score_face_name(u, r.correct or 0, r.total or 8),
    TestType.DIGIT_SPAN_FORWARD: lambda b, u, r: b.score_digit_span(
        u, r.max_span or 0, direction="forward"
    ),
    TestType.DIGIT_SPAN_BACKWARD: lambda b, u, r: b.score_digit_span(
        u, r.max_span or 0, direction="backward"
    ),
    TestType.TRAIL_MAKING_A: lambda b, u, r: b.score_trail_making(
        u, r.time_s or 0.0, r.errors or 0, "A"
    ),
    TestType.TRAIL_MAKING_B: lambda b, u, r: b.score_trail_making(
        u, r.time_s or 0.0, r.errors or 0, "B"
    ),
    TestType.VERBAL_FLUENCY: lambda b, u, r: b.score_verbal_fluency(
        u, r.word_count or 0, r.duration_s or 60.0
    ),
    TestType.STROOP: lambda b, u, r: b.score_stroop(
        u, r.congruent_time_s or 0.0, r.incongruent_time_s or 0.0, r.errors or 0
    ),
    TestType.N_BACK: lambda b, u, r: b.score_n_back(
        u, r.hits or 0, r.misses or 0, r.false_alarms or 0, r.n_level or 2, total_trials=r.total
    ),
    TestType.CLOCK_DRAWING: lambda b, u, r: b.score_clock_drawing(
        u, *(bool(v) for v in _inputs(r, _CLOCK_CRITERIA))
    ),
    TestType.ADAS_COG: lambda b, u, r: b.score_adas_cog(
        u, *(int(v) for v in _inputs(r, _ADAS_SUBTESTS))
    ),
    TestType.CDR_SB: lambda b, u, r: b.score_cdr_sb(
        u, *(float(v) for v in _inputs(r, _CDR_DOMAINS))
    ),
}


def _assess(phase: str, req: CognitiveAssessmentRequest, user_id: str) -> dict[str, Any]:
    """Score ``req.test_type`` from its inputs; refuse missing or invalid counts with 422."""
    missing = [name for name in ASSESSMENT_INPUTS[req.test_type] if getattr(req, name) is None]
    if missing:
        raise HTTPException(422, f"{req.test_type.value} needs {', '.join(missing)} to be scored")
    if req.test_type is TestType.FACE_NAME and (req.correct or 0) > (req.total or 8):
        raise HTTPException(422, "face_name correct count cannot exceed total items")
    if (
        req.test_type is TestType.N_BACK
        and req.total is not None
        and req.total <= (req.hits or 0) + (req.misses or 0)
    ):
        raise HTTPException(422, "n_back total must exceed hits plus misses")
    result = _SCORERS[req.test_type](_get_battery(), user_id, req)
    return {"phase": phase, "user_id": user_id, "test_type": result.test_type, "result": result}


@router.get("/protocol")
def get_protocol() -> Any:
    """Return the static GENUS 40 Hz protocol descriptor."""
    return GENUS_PROTOCOL


@router.get("/tests")
def list_tests() -> Any:
    """List the cognitive-battery test types the protocol scores."""
    return {"tests": [t.value for t in TestType]}


@router.post("/assess/pre")
def pre_assessment(
    req: CognitiveAssessmentRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Score the caller's pre-stimulation result of the requested test."""
    return _assess("pre", req, user_id)


@router.post("/assess/post")
def post_assessment(
    req: CognitiveAssessmentRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Score the caller's post-stimulation result of the requested test."""
    return _assess("post", req, user_id)


@router.get("/results")
def get_results(user_id: str = Depends(get_current_user_id)) -> Any:
    """Return all cognitive-battery results recorded for the caller."""
    battery = _get_battery()
    from dataclasses import asdict

    return [asdict(r) for r in battery.get_results(user_id)]


@router.post("/score/face-name")
def score_face_name(
    req: CognitiveScoreRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Score the face-name associative memory test."""
    b = _get_battery()
    return b.score_face_name(user_id, req.correct or 0, req.total or 8)


@router.post("/score/trail-making")
def score_trail_making(
    req: CognitiveScoreRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Score the trail-making test (version A or B) from completion time."""
    b = _get_battery()
    return b.score_trail_making(user_id, req.time_s or 0.0, req.errors or 0, req.version or "A")


@router.post("/score/verbal-fluency")
def score_verbal_fluency(
    req: CognitiveScoreRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Score the verbal-fluency test from the word count."""
    b = _get_battery()
    return b.score_verbal_fluency(user_id, req.word_count or 0)


@router.post("/score/stroop")
def score_stroop(
    req: CognitiveScoreRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Score the Stroop colour-word test from congruent vs incongruent times."""
    b = _get_battery()
    return b.score_stroop(
        user_id,
        req.congruent_time_s or 0.0,
        req.incongruent_time_s or 0.0,
        req.errors or 0,
    )


@router.post("/score/n-back")
def score_n_back(
    req: CognitiveScoreRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Score the N-back working-memory task via a d-prime sensitivity metric."""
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
    """Score the clock-drawing test on the Shulman 6-point criteria."""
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
