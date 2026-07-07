# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocolgen
"""REST endpoints for AI protocol generation."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db
from fluctara.protocolgen.engine import ProtocolGenEngine
from fluctara.protocolgen.orm_engine import ORMProtocolGenEngine

router = APIRouter(prefix="/api/v1/protocolgen", tags=["protocolgen"])


_inmem: ProtocolGenEngine | None = None


def _get_inmem() -> ProtocolGenEngine:
    global _inmem
    if _inmem is None:
        _inmem = ProtocolGenEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMProtocolGenEngine:
    return ORMProtocolGenEngine(db=db)

    return _engine


class BlueprintRequest(BaseModel):
    goal: str
    duration_seconds: int = 1800
    template_id: str | None = None
    metadata: dict[str, Any] | None = None


class OutcomeRequest(BaseModel):
    blueprint_id: str
    completed: bool
    self_report_score: float = Field(..., ge=0, le=10)
    evs_score: float | None = None
    duration_actual: int = 0
    notes: str = ""


class TemplateRequest(BaseModel):
    name: str
    goal: str
    stages: list[dict[str, Any]]
    description: str = ""


@router.get("/goals")
def list_goals() -> Any:
    return {"goals": _get_inmem().available_goals()}


@router.post("/blueprints")
def generate_blueprint(
    req: BlueprintRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    bp = _get_inmem().generate_blueprint(
        req.goal,
        req.duration_seconds,
        user_id,
        req.template_id,
        req.metadata,
    )
    return asdict(bp)


@router.get("/blueprints")
def list_blueprints(
    user_id: str = Depends(get_current_user_id),
    limit: int = 20,
) -> Any:
    return {"blueprints": _get_inmem().list_blueprints(user_id, limit)}


@router.get("/blueprints/{blueprint_id}")
def get_blueprint(
    blueprint_id: str,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    bp = _get_inmem().get_blueprint(blueprint_id, owner=user_id)
    if not bp:
        raise HTTPException(404, "Blueprint not found")
    return bp


@router.patch("/blueprints/{blueprint_id}/status")
def update_status(
    blueprint_id: str,
    status: str,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    bp = _get_inmem().update_status(blueprint_id, status, owner=user_id)
    if not bp:
        raise HTTPException(404, "Blueprint not found")
    return bp


@router.get("/blueprints/{blueprint_id}/status")
def get_blueprint_status(
    blueprint_id: str,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Frontend read alias for blueprint status polling."""
    bp = _get_inmem().get_blueprint(blueprint_id, owner=user_id)
    if not bp:
        raise HTTPException(404, "Blueprint not found")
    return {"blueprint_id": blueprint_id, "status": bp.get("status", "unknown")}


@router.post("/templates")
def create_template(req: TemplateRequest) -> Any:
    tpl = _get_inmem().create_template(req.name, req.goal, req.stages, req.description)
    return asdict(tpl)


@router.get("/templates")
def list_templates(goal: str | None = None) -> Any:
    return {"templates": _get_inmem().list_templates(goal)}


@router.get("/templates/{template_id}")
def get_template(template_id: str) -> Any:
    t = _get_inmem().get_template(template_id)
    if not t:
        raise HTTPException(404, "Template not found")
    return t


@router.post("/outcomes")
def record_outcome(
    req: OutcomeRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    rec = _get_inmem().record_outcome(
        req.blueprint_id,
        user_id,
        req.completed,
        req.self_report_score,
        req.evs_score,
        req.duration_actual,
        req.notes,
        owner=user_id,
    )
    return asdict(rec)


@router.get("/outcomes")
def list_outcomes(
    user_id: str = Depends(get_current_user_id),
    limit: int = 50,
) -> Any:
    return {"outcomes": _get_inmem().list_outcomes(user_id, limit)}


@router.get("/efficacy/{goal}")
def predict_efficacy(goal: str, user_id: str = Depends(get_current_user_id)) -> Any:
    return _get_inmem().predict_efficacy(goal, user_id)


@router.get("/recommendations")
def recommend_goals(user_id: str = Depends(get_current_user_id)) -> Any:
    return {"recommendations": _get_inmem().recommend_goals(user_id)}
