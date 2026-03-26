# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Personalization and questionnaire API routes."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from fluctara.db.deps import get_db
from fluctara.personalization.engine import PersonalizationEngine, UserProfile
from fluctara.personalization.orm_questionnaire import ORMQuestionnaireManager
from fluctara.personalization.orm_scip import ORMSCIPEngine
from fluctara.personalization.research_params import (
    EVIDENCE_PRESETS,
    check_contraindications,
    validate_carrier_beat,
)

router = APIRouter(prefix="/api/v1/personalization", tags=["personalization"])


_inmem: PersonalizationEngine | None = None


def _get_inmem() -> PersonalizationEngine:
    global _inmem
    if _inmem is None:
        _inmem = PersonalizationEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMSCIPEngine:
    return ORMSCIPEngine(db=db)


def _questionnaire(db: Session = Depends(get_db)) -> ORMQuestionnaireManager:
    return ORMQuestionnaireManager(db)


class PersonalizeRequest(BaseModel):
    user_id: str | None = None
    intent: str = "relaxation"
    duration_min: float = Field(default=30.0, ge=5.0, le=120.0)
    current_hour: int | None = Field(default=None, ge=0, le=23)
    age: int | None = Field(default=None, ge=5, le=120)
    iaf_hz: float | None = Field(default=None, ge=7.0, le=14.0)
    chronotype: str | None = None
    dosha: str | None = None
    experience_sessions: int = 0
    sound_sensitivity: float = Field(default=0.0, ge=0.0, le=1.0)
    has_epilepsy: bool = False
    has_pacemaker: bool = False
    has_heart_condition: bool = False
    is_pregnant: bool = False
    has_psychiatric_condition: bool = False


class ValidateRequest(BaseModel):
    carrier_hz: float
    beat_hz: float


class ContraindicationRequest(BaseModel):
    conditions: dict[str, bool]


class SubmitQuestionnaireRequest(BaseModel):
    template_id: str
    responses: dict[str, object]
    session_id: str | None = None
    user_id: str | None = None


@router.post("/personalize")
async def personalize(req: PersonalizeRequest):
    user = UserProfile(
        user_id=req.user_id,
        age=req.age,
        iaf_hz=req.iaf_hz,
        chronotype=req.chronotype,
        dosha=req.dosha,
        experience_sessions=req.experience_sessions,
        sound_sensitivity=req.sound_sensitivity,
        has_epilepsy=req.has_epilepsy,
        has_pacemaker=req.has_pacemaker,
        has_heart_condition=req.has_heart_condition,
        is_pregnant=req.is_pregnant,
        has_psychiatric_condition=req.has_psychiatric_condition,
    )
    result = _get_inmem().create_profile(user, req.intent, req.duration_min, req.current_hour)
    return asdict(result)


@router.get("/research-presets")
async def list_research_presets():
    return {k: asdict(v) for k, v in EVIDENCE_PRESETS.items()}


@router.get("/research-presets/{preset_id}")
async def get_research_preset(preset_id: str):
    p = EVIDENCE_PRESETS.get(preset_id)
    if p is None:
        return {"detail": "Not found"}, 404
    return asdict(p)


@router.post("/validate")
async def validate_params(req: ValidateRequest):
    valid, warnings = validate_carrier_beat(req.carrier_hz, req.beat_hz)
    return {"valid": valid, "warnings": warnings}


@router.post("/contraindications")
async def check_contras(req: ContraindicationRequest):
    safe, warnings = check_contraindications(req.conditions)
    return {"safe": safe, "warnings": warnings}


@router.get("/questionnaires")
async def list_questionnaire_templates(mgr: ORMQuestionnaireManager = Depends(_questionnaire)):
    return [
        {"id": t.id, "name": t.name, "timing": t.timing.value, "question_count": len(t.questions)}
        for t in mgr.list_templates()
    ]


@router.get("/questionnaires/{template_id}")
async def get_questionnaire(
    template_id: str, mgr: ORMQuestionnaireManager = Depends(_questionnaire)
):
    t = mgr.get_template(template_id)
    if t is None:
        return {"detail": "Not found"}, 404
    return {
        "id": t.id,
        "name": t.name,
        "timing": t.timing.value,
        "version": t.version,
        "questions": [asdict(q) for q in t.questions],
    }


@router.post("/questionnaires/submit")
async def submit_questionnaire(
    req: SubmitQuestionnaireRequest, mgr: ORMQuestionnaireManager = Depends(_questionnaire)
):
    qr = mgr.submit(
        template_id=req.template_id,
        responses=req.responses,
        session_id=req.session_id,
        user_id=req.user_id,
    )
    return {"id": qr.id, "template_id": qr.template_id, "submitted_at": qr.submitted_at}


@router.get("/questionnaires/responses/{session_id}")
async def get_session_responses(
    session_id: str, mgr: ORMQuestionnaireManager = Depends(_questionnaire)
):
    responses = mgr.get_for_session(session_id)
    return [
        {
            "id": r.id,
            "template_id": r.template_id,
            "timing": r.timing.value,
            "responses": r.responses,
            "submitted_at": r.submitted_at,
        }
        for r in responses
    ]
