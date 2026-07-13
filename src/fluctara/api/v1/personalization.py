# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Personalization
"""Personalization and questionnaire API routes."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db
from fluctara.personalization.orm_questionnaire import ORMQuestionnaireManager
from fluctara.personalization.profile_builder import ResonanceProfileBuilder, UserProfile
from fluctara.personalization.questionnaire import Timing
from fluctara.personalization.research_params import (
    EVIDENCE_PRESETS,
    check_contraindications,
    validate_carrier_beat,
)
from fluctara.platform.orm_identity import ensure_orm_user

router = APIRouter(prefix="/api/v1/personalization", tags=["personalization"])


_inmem: ResonanceProfileBuilder | None = None


def _get_inmem() -> ResonanceProfileBuilder:
    global _inmem
    if _inmem is None:
        _inmem = ResonanceProfileBuilder()
    return _inmem


def _questionnaire(db: Session = Depends(get_db)) -> ORMQuestionnaireManager:
    return ORMQuestionnaireManager(db)


class PersonalizeRequest(BaseModel):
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
    timing: Timing | None = None


def _questionnaire_response_payload(response: Any) -> dict[str, Any]:
    timing = response.timing.value if hasattr(response.timing, "value") else response.timing
    return {
        "id": response.id,
        "template_id": response.template_id,
        "session_id": response.session_id,
        "timing": timing,
        "responses": response.responses,
        "submitted_at": response.submitted_at,
        "user_id": response.user_id,
    }


@router.get("/profile")
async def get_profile(user_id: str = Depends(get_current_user_id)) -> Any:
    """Return user personalization profile."""
    eng = _get_inmem()
    profile = eng.get_profile(user_id) if hasattr(eng, "get_profile") else None
    if profile:
        return asdict(profile) if hasattr(profile, "__dataclass_fields__") else profile
    return {
        "user_id": user_id,
        "intent": "relaxation",
        "experience_sessions": 0,
        "sound_sensitivity": 0.0,
        "preferences": {},
    }


@router.patch("/profile")
async def update_profile(data: dict[str, Any], user_id: str = Depends(get_current_user_id)) -> None:
    """Update user personalization profile fields."""
    eng = _get_inmem()
    if hasattr(eng, "update_profile"):
        eng.update_profile(user_id, data)


@router.get("/recommend")
async def recommend(user_id: str = Depends(get_current_user_id)) -> Any:
    """Recommend personalisation parameters for user."""
    eng = _get_inmem()
    if hasattr(eng, "recommend"):
        return eng.recommend(user_id)
    return {
        "user_id": user_id,
        "recommendations": [
            {"type": "protocol", "value": "hrv_coherence", "reason": "default"},
            {"type": "duration", "value": 30, "reason": "starter"},
        ],
    }


@router.get("/preferences")
async def get_preferences(user_id: str = Depends(get_current_user_id)) -> Any:
    """Return user sound/session preferences."""
    eng = _get_inmem()
    if hasattr(eng, "get_preferences"):
        return eng.get_preferences(user_id)
    return {"user_id": user_id, "preferences": {}}


@router.post("/preferences")
async def set_preferences(
    data: dict[str, Any], user_id: str = Depends(get_current_user_id)
) -> None:
    """Set user sound/session preferences."""
    eng = _get_inmem()
    if hasattr(eng, "set_preferences"):
        eng.set_preferences(user_id, data)


@router.get("/contraindications")
async def get_contraindications() -> Any:
    """Return list of known contraindication types."""
    return [
        {"id": "epilepsy", "severity": "critical", "description": "Photosensitive epilepsy"},
        {"id": "pacemaker", "severity": "critical", "description": "Cardiac pacemaker"},
        {"id": "heart_condition", "severity": "high", "description": "Heart condition"},
        {"id": "pregnancy", "severity": "moderate", "description": "Pregnancy"},
        {"id": "psychiatric", "severity": "moderate", "description": "Psychiatric condition"},
    ]


@router.get("/validate")
async def validate_user(user_id: str = Depends(get_current_user_id)) -> Any:
    """Validate user profile completeness for safe entrainment."""
    eng = _get_inmem()
    profile = eng.get_profile(user_id) if hasattr(eng, "get_profile") else None
    if profile and hasattr(profile, "has_epilepsy"):
        warnings = []
        if profile.has_epilepsy:
            warnings.append("Photosensitive epilepsy — avoid visual entrainment")
        if profile.has_pacemaker:
            warnings.append("Pacemaker — avoid low-frequency protocols")
        return {"valid": len(warnings) == 0, "warnings": warnings, "user_id": user_id}
    return {"valid": True, "warnings": [], "user_id": user_id}


@router.post("/personalize")
async def personalize(req: PersonalizeRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Personalise entrainment for the authenticated user."""
    user = UserProfile(
        user_id=user_id,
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
async def list_research_presets() -> Any:
    return {k: asdict(v) for k, v in EVIDENCE_PRESETS.items()}


@router.get("/research-presets/{preset_id}")
async def get_research_preset(preset_id: str) -> Any:
    p = EVIDENCE_PRESETS.get(preset_id)
    if p is None:
        raise HTTPException(status_code=404, detail="Not found")
    return asdict(p)


@router.post("/validate")
async def validate_params(req: ValidateRequest) -> Any:
    valid, warnings = validate_carrier_beat(req.carrier_hz, req.beat_hz)
    return {"valid": valid, "warnings": warnings}


@router.post("/contraindications")
async def check_contras(req: ContraindicationRequest) -> Any:
    safe, warnings = check_contraindications(req.conditions)
    return {"safe": safe, "warnings": warnings}


@router.get("/questionnaires")
async def list_questionnaire_templates(
    mgr: ORMQuestionnaireManager = Depends(_questionnaire),
) -> Any:
    return [
        {"id": t.id, "name": t.name, "timing": t.timing.value, "question_count": len(t.questions)}
        for t in mgr.list_templates()
    ]


@router.get("/questionnaires/responses")
async def list_questionnaire_responses(
    session_id: str | None = None,
    template_id: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    user_id: str = Depends(get_current_user_id),
    mgr: ORMQuestionnaireManager = Depends(_questionnaire),
) -> Any:
    responses = mgr.list_responses(
        session_id=session_id,
        user_id=user_id,
        template_id=template_id,
        limit=limit,
    )
    return {
        "count": len(responses),
        "responses": [_questionnaire_response_payload(r) for r in responses],
    }


@router.post("/questionnaires/responses")
async def submit_questionnaire_response(
    req: SubmitQuestionnaireRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
    mgr: ORMQuestionnaireManager = Depends(_questionnaire),
) -> Any:
    ensure_orm_user(db, user_id)
    response = mgr.submit(
        template_id=req.template_id,
        responses=req.responses,
        session_id=req.session_id,
        user_id=user_id,
        timing=req.timing,
    )
    return _questionnaire_response_payload(response)


@router.get("/questionnaires/recommended-battery")
async def recommended_questionnaire_battery(
    session_id: str | None = None,
    user_id: str = Depends(get_current_user_id),
    mgr: ORMQuestionnaireManager = Depends(_questionnaire),
) -> Any:
    return mgr.recommend_battery(user_id, session_id)


@router.get("/questionnaires/{template_id}")
async def get_questionnaire(
    template_id: str, mgr: ORMQuestionnaireManager = Depends(_questionnaire)
) -> Any:
    t = mgr.get_template(template_id)
    if t is None:
        raise HTTPException(status_code=404, detail="Not found")
    return {
        "id": t.id,
        "name": t.name,
        "timing": t.timing.value,
        "version": t.version,
        "questions": [asdict(q) for q in t.questions],
    }


@router.post("/questionnaires/submit")
async def submit_questionnaire(
    req: SubmitQuestionnaireRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
    mgr: ORMQuestionnaireManager = Depends(_questionnaire),
) -> Any:
    ensure_orm_user(db, user_id)
    qr = mgr.submit(
        template_id=req.template_id,
        responses=req.responses,
        session_id=req.session_id,
        user_id=user_id,
        timing=req.timing,
    )
    return _questionnaire_response_payload(qr)


@router.get("/questionnaires/responses/{session_id}")
async def get_session_responses(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    mgr: ORMQuestionnaireManager = Depends(_questionnaire),
) -> Any:
    # Scope to the caller's own responses — a foreign session_id filters down to an
    # empty list (no 404 existence oracle), mirroring list_questionnaire_responses.
    responses = mgr.list_responses(session_id=session_id, user_id=user_id)
    return [_questionnaire_response_payload(r) for r in responses]
