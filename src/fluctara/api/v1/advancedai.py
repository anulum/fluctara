# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Advancedai
"""REST endpoints for Advanced AI & Personalisation — ORM-backed."""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.db.deps import Session, get_db
from fluctara.first_use import made_once

if TYPE_CHECKING:
    from fluctara.advancedai.orm_models import ORMModelStore
    from fluctara.advancedai.suite import AdvancedAISuite

router = APIRouter(prefix="/api/v1/advancedai", tags=["advancedai"])


class CoachingStyleRequest(StrEnum):
    """Allowed coaching-style query values for the chat endpoint."""

    ENCOURAGING = "encouraging"
    ANALYTICAL = "analytical"
    MEDITATIVE = "meditative"
    SCIENTIFIC = "scientific"
    HOLISTIC = "holistic"


_inmem: AdvancedAISuite | None = None


@made_once
def _get_inmem() -> AdvancedAISuite:
    global _inmem
    if _inmem is None:
        from fluctara.advancedai.suite import AdvancedAISuite

        _inmem = AdvancedAISuite()
    return _inmem


def erase_user_data(user_id: str) -> int:
    """Remove an account's in-memory birth date and learning records without loading the suite."""
    return _inmem.erase_user(user_id) if _inmem is not None else 0


def _engine(db: Session = Depends(get_db)) -> ORMModelStore:
    from fluctara.advancedai.orm_models import ORMModelStore

    return ORMModelStore(db=db)


class BirthDateRequest(BaseModel):
    """Payload for setting the caller's birth date."""

    birth_date: date


class RecommendRequest(BaseModel):
    """Payload for heuristic goal recommendations."""

    biometrics: dict[str, Any] | None = None
    goals: list[str] | None = None


class ProtocolGenerateRequest(BaseModel):
    """Payload for generating an adapted protocol."""

    goal: str
    user_profile: dict[str, Any] | None = None
    current_state: dict[str, Any] | None = None


class SessionLearnRequest(BaseModel):
    """Payload for recording one completed session rating."""

    model_config = ConfigDict(allow_inf_nan=False)
    goal: str
    protocol: str
    effectiveness: float = Field(..., ge=0.0, le=1.0)
    duration: int = Field(..., ge=1)


class ChatRequest(BaseModel):
    """Payload for requesting a supportive coaching reply."""

    message: str
    style: CoachingStyleRequest = CoachingStyleRequest.ENCOURAGING
    context: dict[str, Any] | None = None


@router.post("/biorhythm/set-birthdate")
def set_birthdate(
    req: BirthDateRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Store the authenticated caller's birth date for biorhythm calculations."""
    _get_inmem().set_user_birth_date(user_id, req.birth_date)
    return {
        "status": "ok",
        "user_id": user_id,
        "birth_date": req.birth_date.isoformat(),
    }


@router.get("/biorhythm")
def get_biorhythm(
    user_id: str = Depends(get_current_user_id), target_date: date | None = None
) -> Any:
    """Return the caller's state for ``target_date``, by default today in the account's zone."""
    from dataclasses import asdict

    result = _get_inmem().get_biorhythm(user_id, target_date)
    if result is None:
        raise HTTPException(404, "Birth date not set for user")
    return asdict(result)


@router.get("/biorhythm/forecast")
def get_forecast(
    user_id: str = Depends(get_current_user_id),
    days: int = Query(7, ge=1, le=365),
) -> Any:
    """Return the caller's bounded biorhythm forecast for ``1..365`` days."""
    result = _get_inmem().get_biorhythm_forecast(user_id, days)
    if result is None:
        raise HTTPException(404, "Birth date not set for user")
    return {"forecast": result}


@router.post("/recommend")
def recommend(
    req: RecommendRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Rank goals for the caller; readings in ``biometrics`` need the biometric choice."""
    from dataclasses import asdict

    from fluctara.advancedai.suite import NumericHintRefusal

    if req.biometrics:
        require_biometric_choice(user_id)
    try:
        result = _get_inmem().get_recommendation(user_id, req.biometrics, req.goals)
    except NumericHintRefusal as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return asdict(result)


@router.post("/protocol/generate")
def generate_protocol(
    req: ProtocolGenerateRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Adapt a template after checking consent for any supplied current state."""
    from dataclasses import asdict

    from fluctara.advancedai.suite import NumericHintRefusal

    if req.current_state is not None:
        require_biometric_choice(user_id)
    try:
        result = _get_inmem().generate_protocol(
            req.goal, user_id, req.user_profile, req.current_state
        )
    except NumericHintRefusal as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return asdict(result)


@router.post("/learn/session")
def record_session(
    req: SessionLearnRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMModelStore = Depends(_engine),
) -> Any:
    """Record a session rating in memory and persist an owner-scoped training-run row."""
    _get_inmem().record_session_outcome(
        user_id, req.goal, req.protocol, req.effectiveness, req.duration
    )
    eng.log_training_run(
        req.protocol,
        1,
        {"effectiveness": req.effectiveness, "duration": req.duration},
        user_id=user_id,
    )
    return {"status": "recorded"}


@router.get("/learn/patterns")
def get_patterns(user_id: str = Depends(get_current_user_id)) -> Any:
    """Return the authenticated caller's session count and top recorded goals."""
    return _get_inmem().get_user_patterns(user_id)


@router.post("/coach/chat")
def coach_chat(
    req: ChatRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Return a style- and mood-aware coaching reply for the caller's message."""
    from dataclasses import asdict

    from fluctara.advancedai.suite import CoachingStyle

    result = _get_inmem().chat(
        user_id,
        req.message,
        CoachingStyle(req.style.value),
        req.context,
    )
    return asdict(result)


@router.get("/coach/styles")
def list_styles() -> Any:
    """List the supported coaching styles."""
    return {"styles": [s.value for s in CoachingStyleRequest]}
