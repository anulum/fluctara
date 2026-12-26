# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Analytics
"""REST endpoints for analytics, goals, and insights — ORM-backed."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from fluctara.analytics.orm_session_analytics import ORMSessionAnalytics
from fluctara.analytics.session_analytics import SessionRecord
from fluctara.analytics.windows import ReportRange
from fluctara.api.v1._biometric_write import reserve_biometric_write
from fluctara.api.v1.deps import ListLimit, get_current_user_id
from fluctara.api.v1.plan_access import visible_since, within_window
from fluctara.db.deps import Session, get_db

router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"])


def _engine(db: Session = Depends(get_db)) -> ORMSessionAnalytics:
    return ORMSessionAnalytics(db=db)


class RecordSessionRequest(BaseModel):
    """Payload for recording one completed or partial session."""

    protocol_type: str = "instant_calm"
    protocol_id: str | None = None
    duration_seconds: int = Field(300, gt=0)
    duration_s: int | None = Field(None, gt=0)
    completed: bool = True
    pre_rating: int | None = None
    post_rating: int | None = None
    biometrics: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)


class CreateGoalRequest(BaseModel):
    """Payload for creating one user practice goal."""

    model_config = ConfigDict(allow_inf_nan=False)
    goal_type: str = "meditation"
    target_value: float = 10.0
    unit: str = "sessions"
    target_days: int = 30


@router.post("/sessions/record", summary="Record a session for analytics")
def record_session(
    req: RecordSessionRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSessionAnalytics = Depends(_engine),
) -> Any:
    """Persist a completed session's metrics into the caller's analytics store.

    Readings in ``biometrics`` need the biometric choice.
    """
    if req.biometrics:
        reserve_biometric_write(user_id, lambda: eng.reserve(user_id))
    protocol_type = req.protocol_id or req.protocol_type
    duration_seconds = req.duration_s or req.duration_seconds
    rec = SessionRecord(
        session_id=uuid.uuid4().hex[:16],
        user_id=user_id,
        protocol_type=protocol_type,
        started_at=datetime.now(UTC).isoformat(),
        duration_seconds=duration_seconds,
        completed=req.completed,
        pre_rating=req.pre_rating,
        post_rating=req.post_rating,
        biometrics=req.biometrics,
        tags=req.tags,
    )
    return eng.record_session(rec)


@router.get("/metrics", summary="Get aggregate metrics")
def get_metrics(
    time_range: ReportRange = "month",
    user_id: str = Depends(get_current_user_id),
    eng: ORMSessionAnalytics = Depends(_engine),
) -> Any:
    """Return the caller's aggregate practice metrics for the selected rolling window."""
    return eng.get_metrics(user_id, time_range)


@router.get("/history", summary="Get session history")
def get_history(
    limit: ListLimit = 50,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSessionAnalytics = Depends(_engine),
    since: Annotated[datetime | None, Depends(visible_since)] = None,
) -> Any:
    """Return the caller's recent session history within the window of the plan."""
    return {"sessions": within_window(eng.get_history(user_id, limit), since)}


@router.get("/trends", summary="Get metric trends")
def get_trends(
    metric: str = "duration",
    user_id: str = Depends(get_current_user_id),
    eng: ORMSessionAnalytics = Depends(_engine),
) -> Any:
    """Return time-series trends across the caller's sessions."""
    return eng.get_trends(user_id, metric)


@router.post("/goals", summary="Create a goal")
def create_goal(
    req: CreateGoalRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSessionAnalytics = Depends(_engine),
) -> Any:
    """Create a practice goal for the caller."""
    return eng.create_goal(user_id, req.goal_type, req.target_value, req.unit)


@router.get("/goals", summary="List goals")
def get_goals(
    user_id: str = Depends(get_current_user_id),
    eng: ORMSessionAnalytics = Depends(_engine),
) -> Any:
    """Return the caller's practice goals."""
    return {"goals": eng.get_goals(user_id)}


@router.patch("/goals/{goal_id}", summary="Update a goal")
def update_goal(
    goal_id: str,
    current: float = Query(0.0, allow_inf_nan=False),
    user_id: str = Depends(get_current_user_id),
    eng: ORMSessionAnalytics = Depends(_engine),
) -> Any:
    """Update one of the caller's goals (progress or target)."""
    g = eng.update_goal(user_id, goal_id, current)
    if not g:
        raise HTTPException(404, "Goal not found")
    return g


@router.get("/insights", summary="Get insights")
def get_insights(
    limit: ListLimit = 10,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSessionAnalytics = Depends(_engine),
) -> Any:
    """Return generated insights from the caller's analytics."""
    return {"insights": eng.get_insights(user_id, limit)}


# ---------------------------------------------------------------------------
# Token-bound path aliases for the legacy SvelteKit client, which calls
# /analytics/{metrics,trends,goals,insights}/{user_id}. The path id is ignored
# and the authenticated user's own analytics are served — a path id can no
# longer read another user's metrics, trends, goals or insights.
# ---------------------------------------------------------------------------


@router.get("/metrics/{path_user_id}", summary="Get aggregate metrics (legacy path)")
def get_metrics_by_path(
    path_user_id: str,
    time_range: ReportRange = "month",
    user_id: str = Depends(get_current_user_id),
    eng: ORMSessionAnalytics = Depends(_engine),
) -> Any:
    """Legacy path-scoped alias for /metrics; serves the authenticated caller."""
    del path_user_id
    return eng.get_metrics(user_id, time_range)


@router.get("/trends/{path_user_id}", summary="Get trends (legacy path)")
def get_trends_by_path(
    path_user_id: str,
    metric: str = "duration",
    user_id: str = Depends(get_current_user_id),
    eng: ORMSessionAnalytics = Depends(_engine),
) -> Any:
    """Legacy path-scoped alias for /trends; serves the authenticated caller."""
    del path_user_id
    return eng.get_trends(user_id, metric)


@router.get("/goals/{path_user_id}", summary="List goals (legacy path)")
def get_goals_by_path(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSessionAnalytics = Depends(_engine),
) -> Any:
    """Legacy path-scoped alias for /goals; serves the authenticated caller."""
    del path_user_id
    return {"goals": eng.get_goals(user_id)}


@router.get("/insights/{path_user_id}", summary="Get insights (legacy path)")
def get_insights_by_path(
    path_user_id: str,
    limit: ListLimit = 10,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSessionAnalytics = Depends(_engine),
) -> Any:
    """Legacy path-scoped alias for /insights; serves the authenticated caller."""
    del path_user_id
    return {"insights": eng.get_insights(user_id, limit)}


@router.post("/insights/{insight_id}/dismiss", summary="Dismiss an insight")
def dismiss_insight(
    insight_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSessionAnalytics = Depends(_engine),
) -> Any:
    """Mark one of the caller's insights as dismissed."""
    ok = eng.dismiss_insight(user_id, insight_id)
    if not ok:
        raise HTTPException(404, "Insight not found")
    return {"dismissed": True}
