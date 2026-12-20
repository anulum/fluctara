# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocolgen
"""Generate session blueprints from built-in profiles or shared templates.

Generated blueprints and recorded outcomes are per-user; generation templates
are shared. All of it persists through the ORM ``GenericStore`` behind a
request-scoped :class:`BlueprintGenerator`, so a generated session blueprint,
a template or a logged outcome survives a process restart.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from fluctara.api.v1.deps import ListLimit, get_current_user_id
from fluctara.db.deps import get_db
from fluctara.privacy.score_retention import score_write
from fluctara.protocolgen.blueprints import BlueprintGenerator, InvalidDuration

router = APIRouter(prefix="/api/v1/protocolgen", tags=["protocolgen"])


def _suite(db: Session = Depends(get_db)) -> BlueprintGenerator:
    """Resolve a request-scoped blueprint generator bound to the DB session."""
    return BlueprintGenerator(db=db)


class BlueprintRequest(BaseModel):
    """Request a positive whole number of seconds and an optional shared template."""

    goal: str
    duration_seconds: int = Field(1800, strict=True, gt=0)
    template_id: str | None = None
    metadata: dict[str, Any] | None = None


class OutcomeRequest(BaseModel):
    """Record completion, a self-report from zero to ten and optional session details."""

    model_config = ConfigDict(allow_inf_nan=False)
    blueprint_id: str
    completed: bool
    self_report_score: float = Field(..., ge=0, le=10)
    evs_score: float | None = None
    duration_actual: int = Field(0, strict=True, ge=0)
    notes: str = ""


class TemplateRequest(BaseModel):
    """Define shared stages with nonnegative duration weights and a positive total."""

    name: str
    goal: str
    stages: list[dict[str, Any]]
    description: str = ""


@router.get("/goals")
def list_goals(suite: BlueprintGenerator = Depends(_suite)) -> Any:
    """List the catalogue goals and the number of stages in each built-in profile."""
    return {"goals": suite.available_goals()}


@router.post("/blueprints")
def generate_blueprint(
    req: BlueprintRequest,
    user_id: str = Depends(get_current_user_id),
    suite: BlueprintGenerator = Depends(_suite),
) -> Any:
    """Store a ready blueprint for the caller. A matching template supplies the goal."""
    try:
        bp = suite.generate_blueprint(
            req.goal,
            req.duration_seconds,
            user_id,
            req.template_id,
            req.metadata,
        )
    except InvalidDuration as exc:
        raise HTTPException(422, str(exc)) from exc
    return asdict(bp)


@router.get("/blueprints")
def list_blueprints(
    user_id: str = Depends(get_current_user_id),
    limit: ListLimit = 20,
    suite: BlueprintGenerator = Depends(_suite),
) -> Any:
    """Return the caller's protocol blueprints, up to ``limit`` (1–200)."""
    return {"blueprints": suite.list_blueprints(user_id, limit)}


@router.get("/blueprints/{blueprint_id}")
def get_blueprint(
    blueprint_id: str,
    user_id: str = Depends(get_current_user_id),
    suite: BlueprintGenerator = Depends(_suite),
) -> Any:
    """Retrieve one of the caller's blueprints or return 404."""
    bp = suite.get_blueprint(blueprint_id, owner=user_id)
    if not bp:
        raise HTTPException(404, "Blueprint not found")
    return bp


@router.patch("/blueprints/{blueprint_id}/status")
def update_status(
    blueprint_id: str,
    status: str,
    user_id: str = Depends(get_current_user_id),
    suite: BlueprintGenerator = Depends(_suite),
) -> Any:
    """Set the caller's blueprint status from the status query parameter."""
    bp = suite.update_status(blueprint_id, status, owner=user_id)
    if not bp:
        raise HTTPException(404, "Blueprint not found")
    return bp


@router.get("/blueprints/{blueprint_id}/status")
def get_blueprint_status(
    blueprint_id: str,
    user_id: str = Depends(get_current_user_id),
    suite: BlueprintGenerator = Depends(_suite),
) -> Any:
    """Frontend read alias for blueprint status polling."""
    bp = suite.get_blueprint(blueprint_id, owner=user_id)
    if not bp:
        raise HTTPException(404, "Blueprint not found")
    return {"blueprint_id": blueprint_id, "status": bp.get("status", "unknown")}


@router.post("/templates")
def create_template(req: TemplateRequest, suite: BlueprintGenerator = Depends(_suite)) -> Any:
    """Save a shared template. Omitted stage weights default to one."""
    try:
        tpl = suite.create_template(req.name, req.goal, req.stages, req.description)
    except InvalidDuration as exc:
        raise HTTPException(422, str(exc)) from exc
    return asdict(tpl)


@router.get("/templates")
def list_templates(goal: str | None = None, suite: BlueprintGenerator = Depends(_suite)) -> Any:
    """List shared templates, optionally filtering by goal."""
    return {"templates": suite.list_templates(goal)}


@router.get("/templates/{template_id}")
def get_template(template_id: str, suite: BlueprintGenerator = Depends(_suite)) -> Any:
    """Look up a shared template by ID or return 404."""
    t = suite.get_template(template_id)
    if not t:
        raise HTTPException(404, "Template not found")
    return t


@router.post("/outcomes")
def record_outcome(
    req: OutcomeRequest,
    user_id: str = Depends(get_current_user_id),
    suite: BlueprintGenerator = Depends(_suite),
) -> Any:
    """Save a report for the caller. An unavailable blueprint gives the goal unknown."""
    with score_write(user_id, req.evs_score is not None):
        rec = suite.record_outcome(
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
    limit: ListLimit = 50,
    suite: BlueprintGenerator = Depends(_suite),
) -> Any:
    """Return the caller's blueprint outcomes, up to ``limit`` (1–200)."""
    return {"outcomes": suite.list_outcomes(user_id, limit)}


@router.get("/efficacy/{goal}")
def predict_efficacy(
    goal: str,
    user_id: str = Depends(get_current_user_id),
    suite: BlueprintGenerator = Depends(_suite),
) -> Any:
    """Average completed self-reports for this goal. Confidence reflects sample count."""
    return suite.predict_efficacy(goal, user_id)


@router.get("/recommendations")
def recommend_goals(
    user_id: str = Depends(get_current_user_id),
    suite: BlueprintGenerator = Depends(_suite),
) -> Any:
    """Rank non-custom goals by the caller's completed self-report averages."""
    return {"recommendations": suite.recommend_goals(user_id)}
