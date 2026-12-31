# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — AI Protocol Generation Standalone Compatibility (Batch C)
"""Compatibility routes for session blueprints under ``/api/v3/ai-gen``.

A blueprint is the stage catalogue for the chosen goal, laid out over the requested
duration: fixed stage names and beat frequencies, product design values, nothing
generated and nothing learned. Outcomes are the caller's own ratings, and the
recommendation names the goal with the caller's best mean rating and says so.

What the earlier version claimed and this one does not: ``efficacy_by_goal`` (it is a
mean self-rating, now named that way), a ``confidence`` that counted outcomes, and stage
``adaptive_conditions`` describing adaptation nothing performs.

Blueprints, outcomes and templates are per-account process state, bounded by
:data:`MAX_BLUEPRINTS`, :data:`MAX_OUTCOMES` and :data:`MAX_TEMPLATES`, and lost on
restart. The history and recommendation URLs take a legacy user identifier
but always resolve the authenticated account. Status counts and templates
are private to that account.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from threading import RLock
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.retention import checked
from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.db.deps import Session
from fluctara.privacy.biometric_routes import is_biometric_name

router = APIRouter(prefix="/api/v3/ai-gen", tags=["ai-gen"])

MAX_BLUEPRINTS = 500
"""Most blueprints one account may hold."""

MAX_OUTCOMES = 2000
"""Most outcome records one account may hold."""

MAX_TEMPLATES = 100
"""Most templates one account may create."""

RATING_BASIS = (
    "Means of the caller's own one-to-five ratings of sessions they said they completed. "
    "A rating is what the person reported, not a measured outcome or an effect."
)
"""What a rating summary is built from."""

BLUEPRINT_METHOD = "stage_catalogue"
"""How a blueprint is produced."""

BLUEPRINT_BASIS = (
    "The goal's stages, their share of the duration and their beat frequencies are "
    "product design values written into the catalogue; the same goal and duration always "
    "give the same blueprint, and nothing is fitted to the person."
)
"""What a blueprint is, and what it is not."""


class SessionGoal(StrEnum):
    """Select a fixed stage catalogue by goal."""

    FOCUS = "focus"
    RELAXATION = "relaxation"
    SLEEP = "sleep"
    MEDITATION = "meditation"
    CREATIVITY = "creativity"
    ENERGY = "energy"
    STRESS_RELIEF = "stress_relief"
    RECOVERY = "recovery"


class BlueprintStatus(StrEnum):
    """Track a draft through activation or archival."""

    DRAFT = "draft"
    ACTIVE = "active"
    ARCHIVED = "archived"


_STAGE_TEMPLATES: dict[SessionGoal, list[dict[str, Any]]] = {
    SessionGoal.FOCUS: [
        {"name": "ramp_up", "duration_fraction": 0.1, "beat_hz": 12.0},
        {"name": "peak_focus", "duration_fraction": 0.7, "beat_hz": 15.0},
        {"name": "wind_down", "duration_fraction": 0.2, "beat_hz": 10.0},
    ],
    SessionGoal.RELAXATION: [
        {"name": "settle", "duration_fraction": 0.2, "beat_hz": 12.0},
        {"name": "alpha_plateau", "duration_fraction": 0.6, "beat_hz": 10.0},
        {"name": "integration", "duration_fraction": 0.2, "beat_hz": 8.0},
    ],
    SessionGoal.SLEEP: [
        {"name": "descent", "duration_fraction": 0.3, "beat_hz": 8.0},
        {"name": "theta_drift", "duration_fraction": 0.4, "beat_hz": 4.0},
        {"name": "delta_hold", "duration_fraction": 0.3, "beat_hz": 2.0},
    ],
    SessionGoal.MEDITATION: [
        {"name": "settle", "duration_fraction": 0.2, "beat_hz": 8.0},
        {"name": "theta_hold", "duration_fraction": 0.6, "beat_hz": 6.0},
        {"name": "return", "duration_fraction": 0.2, "beat_hz": 9.0},
    ],
    SessionGoal.CREATIVITY: [
        {"name": "ignite", "duration_fraction": 0.25, "beat_hz": 9.0},
        {"name": "flow", "duration_fraction": 0.5, "beat_hz": 7.5},
        {"name": "capture", "duration_fraction": 0.25, "beat_hz": 10.0},
    ],
    SessionGoal.ENERGY: [
        {"name": "rise", "duration_fraction": 0.2, "beat_hz": 15.0},
        {"name": "peak_energy", "duration_fraction": 0.6, "beat_hz": 20.0},
        {"name": "cooldown", "duration_fraction": 0.2, "beat_hz": 12.0},
    ],
    SessionGoal.STRESS_RELIEF: [
        {"name": "down_regulate", "duration_fraction": 0.3, "beat_hz": 10.0},
        {"name": "calm_alpha", "duration_fraction": 0.5, "beat_hz": 9.0},
        {"name": "restore", "duration_fraction": 0.2, "beat_hz": 8.0},
    ],
    SessionGoal.RECOVERY: [
        {"name": "rest", "duration_fraction": 0.4, "beat_hz": 6.0},
        {"name": "parasympathetic_boost", "duration_fraction": 0.4, "beat_hz": 4.0},
        {"name": "integration", "duration_fraction": 0.2, "beat_hz": 7.0},
    ],
}


def _build_stages(goal: SessionGoal, duration_sec: int) -> list[dict[str, Any]]:
    """Allocate whole seconds in order and assign the remainder to the final stage."""
    template = _STAGE_TEMPLATES[goal]
    stages: list[dict[str, Any]] = []
    cursor = 0
    for i, seg in enumerate(template):
        seg_duration = int(duration_sec * seg["duration_fraction"])
        # Last stage absorbs remainder to keep total == duration_sec.
        if i == len(template) - 1:
            seg_duration = duration_sec - cursor
        stages.append(
            {
                "stage_id": f"stage_{i}",
                "name": seg["name"],
                "start_sec": cursor,
                "duration_sec": seg_duration,
                "beat_frequency_hz": seg["beat_hz"],
            }
        )
        cursor += seg_duration
    return stages


ContextValue = bool | int | float | Annotated[str, Field(max_length=256)]
"""A flat context value; nested structures are not stored."""

Context = Annotated[dict[str, ContextValue], Field(max_length=32)]
"""Caller-supplied context kept with a blueprint, bounded in size."""


class GenerateRequest(BaseModel):
    """One blueprint request."""

    model_config = ConfigDict(allow_inf_nan=False)
    goal: str = Field(min_length=1, max_length=64)
    duration_sec: int = Field(1800, ge=60, le=7200)
    context: Context = Field(default_factory=dict)


class GenerateFromTemplateRequest(BaseModel):
    """One blueprint request built from a stored template."""

    model_config = ConfigDict(allow_inf_nan=False)
    template_id: str = Field(min_length=1, max_length=64)
    context: Context = Field(default_factory=dict)


class CreateTemplateRequest(BaseModel):
    """A reusable stage template."""

    model_config = ConfigDict(allow_inf_nan=False)
    name: str = Field(min_length=1, max_length=120)
    goal: str = Field(min_length=1, max_length=64)
    duration_sec: int = Field(1800, ge=60, le=7200)
    description: str = Field("", max_length=1000)
    stage_overrides: Context = Field(default_factory=dict)


class RecordOutcomeRequest(BaseModel):
    """The caller's own rating of a session run from a blueprint."""

    model_config = ConfigDict(allow_inf_nan=False)
    blueprint_id: str = Field(min_length=1, max_length=64)
    rating: int = Field(..., ge=1, le=5)
    completed: bool = True
    notes: str = Field("", max_length=2000)
    metrics: Annotated[dict[str, float], Field(max_length=32)] = Field(default_factory=dict)


_LOCK = RLock()
_blueprints: dict[str, dict[str, Any]] = {}
_templates: dict[str, dict[str, Any]] = {}
_outcomes: dict[str, dict[str, Any]] = {}


def _parse_goal(goal_str: str) -> SessionGoal:
    """Resolve a case-insensitive goal or report an invalid selection with HTTP 400."""
    try:
        return SessionGoal(goal_str.lower())
    except ValueError as exc:
        raise HTTPException(400, f"Invalid goal: {goal_str}") from exc


def _parse_status(status_str: str) -> BlueprintStatus:
    """Resolve a case-insensitive status filter or raise HTTP 400."""
    try:
        return BlueprintStatus(status_str.lower())
    except ValueError as exc:
        raise HTTPException(400, f"Invalid status: {status_str}") from exc


def _create_blueprint(
    user_id: str,
    goal: SessionGoal,
    duration_sec: int,
    context: dict[str, Any],
    template_id: str | None = None,
) -> dict[str, Any]:
    """Lay the goal's stages over ``duration_sec`` and store the blueprint for ``user_id``.

    Parameters
    ----------
    user_id : str
        Account identifier used to scope the operation.
    goal : SessionGoal
        Session objective used to select or evaluate a protocol.
    duration_sec : int
        Total seconds to distribute across the stages.
    context : dict[str, Any]
        Session context excluding biometric readings.
    template_id : str | None
        Optional template from which the blueprint was derived.

    Returns
    -------
    dict[str, Any]
        Stored blueprint with the scheduled stages and their durations.

    Raises
    ------
    HTTPException
        422 for body readings in context or 409 at the account limit.
    """
    if any(is_biometric_name(key) for key in context):
        raise HTTPException(422, "Use outcome metrics for body readings.")
    blueprint_id = f"bp_{uuid.uuid4().hex[:12]}"
    blueprint = {
        "blueprint_id": blueprint_id,
        "user_id": user_id,
        "goal": goal.value,
        "duration_sec": duration_sec,
        "context": context,
        "template_id": template_id,
        "stages": _build_stages(goal, duration_sec),
        "status": BlueprintStatus.DRAFT.value,
        "method": BLUEPRINT_METHOD,
        "basis": BLUEPRINT_BASIS,
        "created_at": datetime.now(UTC).isoformat(),
    }
    with _LOCK:
        held = sum(1 for b in _blueprints.values() if b["user_id"] == user_id)
        if held >= MAX_BLUEPRINTS:
            raise HTTPException(409, f"At most {MAX_BLUEPRINTS} blueprints may be held")
        _blueprints[blueprint_id] = checked(blueprint)
    return blueprint


def _owned_blueprint(bp_id: str, user_id: str) -> dict[str, Any]:
    """Resolve a blueprint the caller owns, else 404.

    A blueprint belonging to another account folds into the same 404 a missing
    one returns, so an id cannot be probed for existence across accounts.
    """
    with _LOCK:
        bp = _blueprints.get(bp_id)
    if bp is None or bp["user_id"] != user_id:
        raise HTTPException(404, "Blueprint not found")
    return bp


# -----------------------------------------------------------------------------
# Routes
# -----------------------------------------------------------------------------


@router.get("/status")
def gen_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Report the goals served and how much the caller holds; counts are the caller's own."""
    with _LOCK:
        return {
            "service": "session-blueprints",
            "available": True,
            "blueprint_count": sum(1 for b in _blueprints.values() if b["user_id"] == user_id),
            "template_count": sum(1 for t in _templates.values() if t["user_id"] == user_id),
            "outcome_count": sum(1 for o in _outcomes.values() if o["user_id"] == user_id),
            "supported_goals": [g.value for g in SessionGoal],
            "method": BLUEPRINT_METHOD,
            "basis": BLUEPRINT_BASIS,
        }


@router.post("/generate")
def generate_blueprint(
    request: GenerateRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Create a private draft from the catalogue. Keep body readings out of context."""
    goal = _parse_goal(request.goal)
    return _create_blueprint(user_id, goal, request.duration_sec, request.context)


@router.post("/generate/from-template")
def generate_from_template(
    request: GenerateFromTemplateRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Use the caller's saved goal and duration with fresh non-biometric context."""
    with _LOCK:
        template = _templates.get(request.template_id)
    if template is None or template["user_id"] != user_id:
        raise HTTPException(404, "Template not found")
    goal = SessionGoal(template["goal"])
    return _create_blueprint(
        user_id,
        goal,
        int(template["duration_sec"]),
        request.context,
        template_id=request.template_id,
    )


@router.get("/blueprints")
def list_blueprints(
    status: str | None = Query(None),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    # Always scoped to the authenticated caller — a blueprint carries the
    # caller's private context, so the listing can never span accounts.
    """List the caller's plans, optionally filtered by lifecycle status."""
    status_filter = _parse_status(status) if status else None
    with _LOCK:
        bps = [b for b in _blueprints.values() if b["user_id"] == user_id]
    if status_filter is not None:
        bps = [b for b in bps if b["status"] == status_filter.value]
    return {"blueprints": bps, "count": len(bps)}


@router.get("/blueprints/{bp_id}")
def get_blueprint(
    bp_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Read a private plan. Missing and foreign identifiers both return HTTP 404."""
    return _owned_blueprint(bp_id, user_id)


@router.post("/blueprints/{bp_id}/activate")
def activate_blueprint(
    bp_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Activate a draft. Return HTTP 400 for any missing, foreign or non-draft plan."""
    with _LOCK:
        bp = _blueprints.get(bp_id)
        # A blueprint the caller does not own folds into the same conflated 400
        # a missing / non-draft one returns — no cross-account existence oracle.
        if bp is None or bp["user_id"] != user_id or bp["status"] != BlueprintStatus.DRAFT.value:
            raise HTTPException(400, "Cannot activate (not found or not draft)")
        bp["status"] = BlueprintStatus.ACTIVE.value
    return {"blueprint_id": bp_id, "status": BlueprintStatus.ACTIVE.value}


@router.post("/blueprints/{bp_id}/archive")
def archive_blueprint(
    bp_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Archive the caller's plan, retaining the plan and its recorded outcomes."""
    with _LOCK:
        bp = _owned_blueprint(bp_id, user_id)
        bp["status"] = BlueprintStatus.ARCHIVED.value
    return {"blueprint_id": bp_id, "status": BlueprintStatus.ARCHIVED.value}


@router.post("/templates")
def create_template(
    request: CreateTemplateRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Create a stage template owned by the caller."""
    goal = _parse_goal(request.goal)
    if any(is_biometric_name(key) for key in request.stage_overrides):
        raise HTTPException(422, "Use outcome metrics for body readings.")
    template_id = f"tpl_{uuid.uuid4().hex[:12]}"
    template = {
        "template_id": template_id,
        "user_id": user_id,
        "name": request.name,
        "goal": goal.value,
        "duration_sec": request.duration_sec,
        "description": request.description,
        "stage_overrides": request.stage_overrides,
        "created_at": datetime.now(UTC).isoformat(),
    }
    with _LOCK:
        held = sum(1 for t in _templates.values() if t["user_id"] == user_id)
        if held >= MAX_TEMPLATES:
            raise HTTPException(409, f"At most {MAX_TEMPLATES} templates may be held")
        _templates[template_id] = checked(template)
    return template


@router.get("/templates")
def list_templates(
    goal: str | None = Query(None),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """List the caller's own templates."""
    parsed = _parse_goal(goal) if goal else None
    with _LOCK:
        tpls = [t for t in _templates.values() if t["user_id"] == user_id]
    if parsed is not None:
        tpls = [t for t in tpls if t["goal"] == parsed.value]
    return {"templates": tpls, "count": len(tpls)}


@router.get("/templates/{tpl_id}")
def get_template(tpl_id: str, user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return one of the caller's templates; another account's is not found."""
    with _LOCK:
        tpl = _templates.get(tpl_id)
    if tpl is None or tpl["user_id"] != user_id:
        raise HTTPException(404, "Template not found")
    return tpl


@router.post("/outcomes")
def record_outcome(
    request: RecordOutcomeRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Record the caller's rating of a session run from one of their blueprints.

    A metric named like a body reading (see
    :func:`fluctara.privacy.biometric_routes.is_biometric_name`) needs the explicit
    ``PUR-BIOMETRIC`` choice, because the outcome keeps it; other metrics need none.
    """
    with _LOCK:
        if any(is_biometric_name(name) for name in request.metrics):
            require_biometric_choice(user_id)
        bp = _blueprints.get(request.blueprint_id)
        # An outcome may only be recorded against the caller's own blueprint; a
        # foreign blueprint folds into the same 404 a missing one returns (so it
        # can neither be probed for existence nor have outcomes attached).
        if bp is None or bp["user_id"] != user_id:
            raise HTTPException(404, "Blueprint not found")
        if sum(1 for o in _outcomes.values() if o["user_id"] == user_id) >= MAX_OUTCOMES:
            raise HTTPException(409, f"At most {MAX_OUTCOMES} outcomes may be held")
        outcome_id = f"out_{uuid.uuid4().hex[:12]}"
        outcome = {
            "outcome_id": outcome_id,
            "blueprint_id": request.blueprint_id,
            "user_id": user_id,
            "rating": request.rating,
            "completed": request.completed,
            "notes": request.notes,
            "metrics": request.metrics,
            "goal": bp["goal"],
            "recorded_at": datetime.now(UTC).isoformat(),
        }
        _outcomes[outcome_id] = checked(outcome)
    return outcome


@router.get("/outcomes")
def list_outcomes(
    blueprint_id: str | None = Query(None),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    # Always scoped to the authenticated caller — outcomes carry the caller's
    # own ratings/notes/metrics and never span accounts.
    """List all the caller's ratings, including incomplete sessions, optionally by plan."""
    with _LOCK:
        outs = [o for o in _outcomes.values() if o["user_id"] == user_id]
    if blueprint_id is not None:
        outs = [o for o in outs if o["blueprint_id"] == blueprint_id]
    return {"outcomes": outs, "count": len(outs)}


def _completed_ratings(user_id: str) -> tuple[int, dict[str, float], str | None]:
    """Rank the caller's completed ratings before rounding the displayed means."""
    by_goal: dict[str, list[int]] = {}
    with _LOCK:
        for outcome in _outcomes.values():
            if outcome["user_id"] == user_id and outcome["completed"]:
                by_goal.setdefault(outcome["goal"], []).append(outcome["rating"])
    means = {goal: sum(values) / len(values) for goal, values in by_goal.items()}
    best = max(means, key=lambda goal: (means[goal], goal), default=None)
    return sum(map(len, by_goal.values())), means, best


@router.get("/outcomes/efficacy")
def rating_summary(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Show completed self-ratings by goal. Choose the best mean before rounding to two decimals."""
    count, means, best_goal = _completed_ratings(user_id)
    return {
        "user_id": user_id,
        "sample_count": count,
        "mean_rating_by_goal": {goal: round(mean, 2) for goal, mean in means.items()},
        "best_rated_goal": best_goal,
        "basis": RATING_BASIS,
    }


@router.get("/users/{path_user_id}/history")
def user_history(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    # Blueprint/outcome history is private; serve the token user's own.
    """Return the authenticated account's full history regardless of the legacy path ID."""
    del path_user_id
    with _LOCK:
        bps = [b for b in _blueprints.values() if b["user_id"] == user_id]
        outs = [o for o in _outcomes.values() if o["user_id"] == user_id]
    return {
        "user_id": user_id,
        "blueprint_count": len(bps),
        "outcome_count": len(outs),
        "blueprints": [
            {
                "blueprint_id": b["blueprint_id"],
                "goal": b["goal"],
                "status": b["status"],
                "created_at": b["created_at"],
            }
            for b in bps
        ],
        "outcomes": [
            {
                "outcome_id": o["outcome_id"],
                "blueprint_id": o["blueprint_id"],
                "rating": o["rating"],
                "goal": o["goal"],
                "recorded_at": o["recorded_at"],
            }
            for o in outs
        ],
    }


@router.get("/users/{path_user_id}/recommend")
def recommend(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Rank completed sessions by mean rating, defaulting to relaxation without ratings."""
    del path_user_id
    count, means, best = _completed_ratings(user_id)
    if best is None:
        return {
            "user_id": user_id,
            "recommended_goal": "relaxation",
            "reason": "Default recommendation — no completed rated session yet.",
            "rated_sessions": 0,
            "basis": RATING_BASIS,
        }
    return {
        "user_id": user_id,
        "recommended_goal": best,
        "reason": f"Best average rating ({means[best]:.2f}) across {count} rated sessions.",
        "rated_sessions": count,
        "basis": RATING_BASIS,
    }


def forget_outcome_biometric_metrics(user_id: str, db: Session) -> int:
    """Remove the metrics named like body readings from ``user_id``'s recorded outcomes.

    The rating, the completion flag and the other metrics stay. The ``PUR-BIOMETRIC``
    withdrawal calls this through
    :data:`fluctara.privacy.biometric_retention.BIOMETRIC_FORGETTERS`; outcomes live in process
    memory, so ``db`` is not needed. Returns how many metric values were removed.
    """
    del db
    removed = 0
    with _LOCK:
        for outcome in _outcomes.values():
            if outcome["user_id"] != user_id:
                continue
            names = [name for name in outcome["metrics"] if is_biometric_name(name)]
            for name in names:
                del outcome["metrics"][name]
            removed += len(names)
    return removed


def erase_user_data(user_id: str) -> int:
    """Erase ``user_id``'s blueprints, templates, and recorded outcomes."""
    removed = 0
    with _LOCK:
        for store in (_blueprints, _templates, _outcomes):
            owned = [key for key, item in store.items() if item.get("user_id") == user_id]
            for key in owned:
                del store[key]
                removed += 1
    return removed
