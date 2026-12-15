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
attributed to — and read back by — the caller (no IDOR).

Assessments
-----------
``/assess/pre`` and ``/assess/post`` score the test named by ``test_type`` with that
test's own scorer and the inputs the caller measured; an unknown type or a missing
input is refused (422), and the answer names the type it scored. Earlier versions ignored
``test_type`` and recorded a forward digit span of 7 for every assessment.

Stored results
--------------
Cognitive screening results are health data (GDPR Art. 9). Every scoring route keeps its
result under ``PUR-COGNITIVE`` (owner decision 2026-12-03): without the caller's explicit, current
choice it answers 403 ``privacy_choice_required`` and stores nothing. A kept result is
sealed at rest (:mod:`fluctara.clinical.cognitive_results`), survives a restart, and is
the baseline later results of the same test are compared with. ``/results`` returns the
caller's stored results; withdrawing or refusing ``PUR-COGNITIVE`` deletes them.
"""

from __future__ import annotations

from collections.abc import Callable
from copy import deepcopy
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt
from sqlalchemy.orm import Session

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import get_rights_store, require_processing_allowed
from fluctara.clinical.cognitive_battery import CognitiveBattery, TestResult, TestType
from fluctara.clinical.cognitive_results import (
    COGNITIVE_PURPOSE,
    AssessmentPhase,
    CognitiveResultStore,
    record_cognitive_result,
)
from fluctara.db.deps import get_db
from fluctara.privacy.registry import ProcessingAction

router = APIRouter(prefix="/api/v1/genus", tags=["genus"])

_StrictNumber = StrictInt | StrictFloat
TrailVersion = Literal["A", "B"]


def _require_cognitive_choice(user_id: str) -> None:
    """Refuse a result unless ``PUR-COGNITIVE`` allows collecting it (403 otherwise)."""

    require_processing_allowed(
        user_id, COGNITIVE_PURPOSE, ProcessingAction.COLLECT, get_rights_store()
    )


def _keep(
    db: Session,
    user_id: str,
    phase: AssessmentPhase,
    score: Callable[[CognitiveBattery], TestResult],
) -> TestResult:
    """Check the choice, score against the stored history and keep the result."""

    _require_cognitive_choice(user_id)
    return record_cognitive_result(db, user_id, phase, score, _require_cognitive_choice)


GENUS_PROTOCOL: dict[str, Any] = {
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
    """Strict duration and visual-modality parameters for a GENUS stimulation session."""

    model_config = ConfigDict(extra="forbid", strict=True)
    duration_min: StrictInt = Field(60, ge=10, le=120)
    include_visual: StrictBool = True


class CognitiveScoreRequest(BaseModel):
    """Strict validated inputs for the per-test ``/api/v1/genus/score/*`` endpoints."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    correct: StrictInt | None = Field(None, ge=0)
    total: StrictInt | None = Field(None, ge=1)
    time_s: _StrictNumber | None = Field(None, ge=0.0)
    errors: StrictInt | None = Field(None, ge=0)
    version: TrailVersion | None = None
    word_count: StrictInt | None = Field(None, ge=0)
    duration_s: _StrictNumber | None = Field(None, gt=0.0)
    congruent_time_s: _StrictNumber | None = Field(None, ge=0.0)
    incongruent_time_s: _StrictNumber | None = Field(None, ge=0.0)
    is_match: StrictBool | None = None
    hits: StrictInt | None = Field(None, ge=0)
    misses: StrictInt | None = Field(None, ge=0)
    false_alarms: StrictInt | None = Field(None, ge=0)
    n_level: StrictInt = Field(2, ge=1, le=9)
    contour_ok: StrictBool = True
    numbers_present: StrictBool = True
    numbers_order: StrictBool = True
    numbers_position: StrictBool = True
    hands_present: StrictBool = True
    hands_correct_time: StrictBool = True


class CognitiveAssessmentRequest(BaseModel):
    """One administered test: its type and the inputs that test's scorer reads.

    Every input is optional here; :data:`ASSESSMENT_INPUTS` names the ones each type
    requires, and a missing one is refused rather than defaulted.
    """

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    test_type: TestType
    correct: StrictInt | None = Field(None, ge=0)
    total: StrictInt | None = Field(None, ge=1)
    max_span: StrictInt | None = Field(None, ge=0, le=20)
    time_s: _StrictNumber | None = Field(None, ge=0.0)
    errors: StrictInt | None = Field(None, ge=0)
    word_count: StrictInt | None = Field(None, ge=0)
    duration_s: _StrictNumber | None = Field(None, gt=0.0)
    congruent_time_s: _StrictNumber | None = Field(None, ge=0.0)
    incongruent_time_s: _StrictNumber | None = Field(None, ge=0.0)
    hits: StrictInt | None = Field(None, ge=0)
    misses: StrictInt | None = Field(None, ge=0)
    false_alarms: StrictInt | None = Field(None, ge=0)
    n_level: StrictInt | None = Field(None, ge=1, le=9)
    contour_ok: StrictBool | None = None
    numbers_present: StrictBool | None = None
    numbers_order: StrictBool | None = None
    numbers_position: StrictBool | None = None
    hands_present: StrictBool | None = None
    hands_correct_time: StrictBool | None = None
    word_recall_errors: StrictInt | None = Field(None, ge=0)
    naming_errors: StrictInt | None = Field(None, ge=0)
    command_errors: StrictInt | None = Field(None, ge=0)
    constructional_errors: StrictInt | None = Field(None, ge=0)
    ideational_errors: StrictInt | None = Field(None, ge=0)
    orientation_errors: StrictInt | None = Field(None, ge=0)
    word_recognition_errors: StrictInt | None = Field(None, ge=0)
    memory: _StrictNumber | None = Field(None, ge=0.0, le=3.0)
    orientation: _StrictNumber | None = Field(None, ge=0.0, le=3.0)
    judgment: _StrictNumber | None = Field(None, ge=0.0, le=3.0)
    community: _StrictNumber | None = Field(None, ge=0.0, le=3.0)
    home_hobbies: _StrictNumber | None = Field(None, ge=0.0, le=3.0)
    personal_care: _StrictNumber | None = Field(None, ge=0.0, le=3.0)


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
    TestType.FACE_NAME: lambda b, u, r: b.score_face_name(
        u,
        r.correct if r.correct is not None else 0,
        r.total if r.total is not None else 8,
    ),
    TestType.DIGIT_SPAN_FORWARD: lambda b, u, r: b.score_digit_span(
        u,
        r.max_span if r.max_span is not None else 0,
        direction="forward",
    ),
    TestType.DIGIT_SPAN_BACKWARD: lambda b, u, r: b.score_digit_span(
        u,
        r.max_span if r.max_span is not None else 0,
        direction="backward",
    ),
    TestType.TRAIL_MAKING_A: lambda b, u, r: b.score_trail_making(
        u,
        float(r.time_s) if r.time_s is not None else 0.0,
        r.errors if r.errors is not None else 0,
        "A",
    ),
    TestType.TRAIL_MAKING_B: lambda b, u, r: b.score_trail_making(
        u,
        float(r.time_s) if r.time_s is not None else 0.0,
        r.errors if r.errors is not None else 0,
        "B",
    ),
    TestType.VERBAL_FLUENCY: lambda b, u, r: b.score_verbal_fluency(
        u,
        r.word_count if r.word_count is not None else 0,
        float(r.duration_s) if r.duration_s is not None else 60.0,
    ),
    TestType.STROOP: lambda b, u, r: b.score_stroop(
        u,
        float(r.congruent_time_s) if r.congruent_time_s is not None else 0.0,
        float(r.incongruent_time_s) if r.incongruent_time_s is not None else 0.0,
        r.errors if r.errors is not None else 0,
    ),
    TestType.N_BACK: lambda b, u, r: b.score_n_back(
        u,
        r.hits if r.hits is not None else 0,
        r.misses if r.misses is not None else 0,
        r.false_alarms if r.false_alarms is not None else 0,
        r.n_level if r.n_level is not None else 2,
        total_trials=r.total,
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


def _assess(
    phase: AssessmentPhase, req: CognitiveAssessmentRequest, user_id: str, db: Session
) -> dict[str, Any]:
    """Score ``req.test_type`` from its inputs; refuse missing or invalid counts with 422."""

    missing = [name for name in ASSESSMENT_INPUTS[req.test_type] if getattr(req, name) is None]
    if missing:
        raise HTTPException(422, f"{req.test_type.value} needs {', '.join(missing)} to be scored")
    correct = req.correct if req.correct is not None else 0
    total = req.total if req.total is not None else 8
    if req.test_type is TestType.FACE_NAME and correct > total:
        raise HTTPException(422, "face_name correct count cannot exceed total items")
    hits = req.hits if req.hits is not None else 0
    misses = req.misses if req.misses is not None else 0
    if req.test_type is TestType.N_BACK and req.total is not None and req.total <= hits + misses:
        raise HTTPException(422, "n_back total must exceed hits plus misses")
    result = _keep(
        db, user_id, phase, lambda battery: _SCORERS[req.test_type](battery, user_id, req)
    )
    return {"phase": phase, "user_id": user_id, "test_type": result.test_type, "result": result}


@router.get("/protocol")
def get_protocol() -> dict[str, Any]:
    """Return a detached copy of the static GENUS 40 Hz protocol descriptor."""

    return deepcopy(GENUS_PROTOCOL)


@router.get("/tests")
def list_tests() -> Any:
    """List the cognitive-battery test types the protocol scores."""

    return {"tests": [t.value for t in TestType]}


@router.post("/assess/pre")
def pre_assessment(
    req: CognitiveAssessmentRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> Any:
    """Score and keep the caller's pre-stimulation result of the requested test."""

    return _assess("pre", req, user_id, db)


@router.post("/assess/post")
def post_assessment(
    req: CognitiveAssessmentRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> Any:
    """Score and keep the caller's post-stimulation result of the requested test."""

    return _assess("post", req, user_id, db)


@router.get("/results")
def get_results(
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> Any:
    """Return the caller's stored cognitive results, oldest first, with their phase."""

    return [
        {key: value for key, value in item.items() if key != "sequence"}
        for item in CognitiveResultStore(db).results(user_id)
    ]


@router.post("/score/face-name")
def score_face_name(
    req: CognitiveScoreRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> Any:
    """Score the face-name associative memory test, and keep the result."""

    correct = req.correct if req.correct is not None else 0
    total = req.total if req.total is not None else 8
    if correct > total:
        raise HTTPException(422, "face_name correct count cannot exceed total items")
    return _keep(db, user_id, "score", lambda b: b.score_face_name(user_id, correct, total))


@router.post("/score/trail-making")
def score_trail_making(
    req: CognitiveScoreRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> Any:
    """Score trail making (version A or B) from completion time, and keep the result."""

    time_s = float(req.time_s) if req.time_s is not None else 0.0
    errors = req.errors if req.errors is not None else 0
    version = req.version if req.version is not None else "A"
    return _keep(
        db, user_id, "score", lambda b: b.score_trail_making(user_id, time_s, errors, version)
    )


@router.post("/score/verbal-fluency")
def score_verbal_fluency(
    req: CognitiveScoreRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> Any:
    """Score the verbal-fluency test from the word count and duration, and keep the result."""

    word_count = req.word_count if req.word_count is not None else 0
    duration_s = float(req.duration_s) if req.duration_s is not None else 60.0
    return _keep(
        db, user_id, "score", lambda b: b.score_verbal_fluency(user_id, word_count, duration_s)
    )


@router.post("/score/stroop")
def score_stroop(
    req: CognitiveScoreRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> Any:
    """Score the Stroop test from congruent and incongruent times, and keep the result."""

    congruent = float(req.congruent_time_s) if req.congruent_time_s is not None else 0.0
    incongruent = float(req.incongruent_time_s) if req.incongruent_time_s is not None else 0.0
    errors = req.errors if req.errors is not None else 0
    return _keep(
        db, user_id, "score", lambda b: b.score_stroop(user_id, congruent, incongruent, errors)
    )


@router.post("/score/n-back")
def score_n_back(
    req: CognitiveScoreRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> Any:
    """Score the N-back working-memory task by d-prime sensitivity, and keep the result."""

    hits = req.hits if req.hits is not None else 0
    misses = req.misses if req.misses is not None else 0
    false_alarms = req.false_alarms if req.false_alarms is not None else 0
    if req.total is not None and req.total <= hits + misses:
        raise HTTPException(422, "n_back total must exceed hits plus misses")
    return _keep(
        db,
        user_id,
        "score",
        lambda b: b.score_n_back(
            user_id, hits, misses, false_alarms, req.n_level, total_trials=req.total
        ),
    )


@router.post("/score/clock-drawing")
def score_clock_drawing(
    req: CognitiveScoreRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> Any:
    """Score the clock-drawing test on the Shulman 6-point criteria, and keep the result."""

    return _keep(
        db,
        user_id,
        "score",
        lambda b: b.score_clock_drawing(
            user_id,
            req.contour_ok,
            req.numbers_present,
            req.numbers_order,
            req.numbers_position,
            req.hands_present,
            req.hands_correct_time,
        ),
    )
