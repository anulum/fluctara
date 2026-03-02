# Fluctara Engine
# Copyright (c) 2023-2026 Miroslav Sotek. All rights reserved.
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for AI protocol generation."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fluctara.protocolgen.engine import ProtocolGenEngine

router = APIRouter(prefix="/api/v1/protocolgen", tags=["protocolgen"])

_engine: ProtocolGenEngine | None = None


def _lazy() -> ProtocolGenEngine:
    global _engine
    if _engine is None:
        _engine = ProtocolGenEngine()
    return _engine


class BlueprintRequest(BaseModel):
    goal: str
    duration_seconds: int = 1800
    user_id: str = ""
    template_id: str | None = None
    metadata: dict | None = None


class OutcomeRequest(BaseModel):
    blueprint_id: str
    user_id: str
    completed: bool
    self_report_score: float = Field(..., ge=0, le=10)
    evs_score: float | None = None
    duration_actual: int = 0
    notes: str = ""


class TemplateRequest(BaseModel):
    name: str
    goal: str
    stages: list[dict]
    description: str = ""


@router.get("/goals")
def list_goals():
    return {"goals": _lazy().available_goals()}


@router.post("/blueprints")
def generate_blueprint(req: BlueprintRequest):
    bp = _lazy().generate_blueprint(
        req.goal,
        req.duration_seconds,
        req.user_id,
        req.template_id,
        req.metadata,
    )
    return asdict(bp)


@router.get("/blueprints")
def list_blueprints(user_id: str | None = None, limit: int = 20):
    return {"blueprints": _lazy().list_blueprints(user_id, limit)}


@router.get("/blueprints/{blueprint_id}")
def get_blueprint(blueprint_id: str):
    bp = _lazy().get_blueprint(blueprint_id)
    if not bp:
        raise HTTPException(404, "Blueprint not found")
    return bp


@router.patch("/blueprints/{blueprint_id}/status")
def update_status(blueprint_id: str, status: str):
    bp = _lazy().update_status(blueprint_id, status)
    if not bp:
        raise HTTPException(404, "Blueprint not found")
    return bp


@router.post("/templates")
def create_template(req: TemplateRequest):
    tpl = _lazy().create_template(req.name, req.goal, req.stages, req.description)
    return asdict(tpl)


@router.get("/templates")
def list_templates(goal: str | None = None):
    return {"templates": _lazy().list_templates(goal)}


@router.get("/templates/{template_id}")
def get_template(template_id: str):
    t = _lazy().get_template(template_id)
    if not t:
        raise HTTPException(404, "Template not found")
    return t


@router.post("/outcomes")
def record_outcome(req: OutcomeRequest):
    rec = _lazy().record_outcome(
        req.blueprint_id,
        req.user_id,
        req.completed,
        req.self_report_score,
        req.evs_score,
        req.duration_actual,
        req.notes,
    )
    return asdict(rec)


@router.get("/outcomes")
def list_outcomes(user_id: str | None = None, limit: int = 50):
    return {"outcomes": _lazy().list_outcomes(user_id, limit)}


@router.get("/efficacy/{goal}")
def predict_efficacy(goal: str, user_id: str = ""):
    return _lazy().predict_efficacy(goal, user_id)


@router.get("/recommendations/{user_id}")
def recommend_goals(user_id: str):
    return {"recommendations": _lazy().recommend_goals(user_id)}
