# Fluctara Engine
# Copyright (c) 2023-2026 Miroslav Sotek. All rights reserved.
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for Advanced AI & Personalization (Phase 21)."""

from __future__ import annotations

from dataclasses import asdict
from datetime import date

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fluctara.advancedai.engine import AdvancedAIEngine, CoachingStyle

router = APIRouter(prefix="/api/v1/advancedai", tags=["advancedai"])

_engine: AdvancedAIEngine | None = None


def _lazy() -> AdvancedAIEngine:
    global _engine
    if _engine is None:
        _engine = AdvancedAIEngine()
    return _engine


class BirthDateRequest(BaseModel):
    user_id: str
    birth_date: date


class RecommendRequest(BaseModel):
    user_id: str
    biometrics: dict | None = None
    goals: list[str] | None = None


class ProtocolGenerateRequest(BaseModel):
    goal: str
    user_id: str | None = None
    user_profile: dict | None = None
    current_state: dict | None = None


class SessionLearnRequest(BaseModel):
    user_id: str
    goal: str
    protocol: str
    effectiveness: float = Field(..., ge=0.0, le=1.0)
    duration: int = Field(..., ge=1)


class ChatRequest(BaseModel):
    user_id: str
    message: str
    style: CoachingStyle = CoachingStyle.ENCOURAGING
    context: dict | None = None


@router.post("/biorhythm/set-birthdate")
def set_birthdate(req: BirthDateRequest):
    _lazy().set_user_birth_date(req.user_id, req.birth_date)
    return {"status": "ok", "user_id": req.user_id, "birth_date": req.birth_date.isoformat()}


@router.get("/biorhythm/{user_id}")
def get_biorhythm(user_id: str, target_date: date | None = None):
    result = _lazy().get_biorhythm(user_id, target_date)
    if result is None:
        raise HTTPException(404, "Birth date not set for user")
    return asdict(result)


@router.get("/biorhythm/{user_id}/forecast")
def get_forecast(user_id: str, days: int = 7):
    result = _lazy().get_biorhythm_forecast(user_id, days)
    if result is None:
        raise HTTPException(404, "Birth date not set for user")
    return {"forecast": result}


@router.post("/recommend")
def recommend(req: RecommendRequest):
    result = _lazy().get_recommendation(req.user_id, req.biometrics, req.goals)
    return asdict(result)


@router.post("/protocol/generate")
def generate_protocol(req: ProtocolGenerateRequest):
    result = _lazy().generate_protocol(req.goal, req.user_id, req.user_profile, req.current_state)
    return asdict(result)


@router.post("/learn/session")
def record_session(req: SessionLearnRequest):
    _lazy().record_session_outcome(
        req.user_id, req.goal, req.protocol, req.effectiveness, req.duration
    )
    return {"status": "recorded"}


@router.get("/learn/patterns/{user_id}")
def get_patterns(user_id: str):
    return _lazy().get_user_patterns(user_id)


@router.post("/coach/chat")
def coach_chat(req: ChatRequest):
    result = _lazy().chat(req.user_id, req.message, req.style, req.context)
    return asdict(result)


@router.get("/coach/styles")
def list_styles():
    return {"styles": [s.value for s in CoachingStyle]}
