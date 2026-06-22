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
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.analytics.engine import SessionRecord
from fluctara.analytics.orm_engine import ORMAnalyticsEngine
from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db

router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"])


def _engine(db: Session = Depends(get_db)) -> ORMAnalyticsEngine:
    return ORMAnalyticsEngine(db=db)


class RecordSessionRequest(BaseModel):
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
    goal_type: str = "meditation"
    target_value: float = 10.0
    unit: str = "sessions"
    target_days: int = 30


@router.post("/sessions/record")
def record_session(
    req: RecordSessionRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMAnalyticsEngine = Depends(_engine),
) -> Any:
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


@router.get("/metrics")
def get_metrics(
    time_range: str = "month",
    user_id: str = Depends(get_current_user_id),
    eng: ORMAnalyticsEngine = Depends(_engine),
) -> Any:
    return eng.get_metrics(user_id, time_range)


@router.get("/history")
def get_history(
    limit: int = 50,
    user_id: str = Depends(get_current_user_id),
    eng: ORMAnalyticsEngine = Depends(_engine),
) -> Any:
    return {"sessions": eng.get_history(user_id, limit)}


@router.get("/trends")
def get_trends(
    metric: str = "duration",
    user_id: str = Depends(get_current_user_id),
    eng: ORMAnalyticsEngine = Depends(_engine),
) -> Any:
    return eng.get_trends(user_id, metric)


@router.post("/goals")
def create_goal(
    req: CreateGoalRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMAnalyticsEngine = Depends(_engine),
) -> Any:
    return eng.create_goal(user_id, req.goal_type, req.target_value, req.unit)


@router.get("/goals")
def get_goals(
    user_id: str = Depends(get_current_user_id),
    eng: ORMAnalyticsEngine = Depends(_engine),
) -> Any:
    return {"goals": eng.get_goals(user_id)}


@router.patch("/goals/{goal_id}")
def update_goal(
    goal_id: str,
    current: float = 0.0,
    user_id: str = Depends(get_current_user_id),
    eng: ORMAnalyticsEngine = Depends(_engine),
) -> Any:
    g = eng.update_goal(user_id, goal_id, current)
    if not g:
        raise HTTPException(404, "Goal not found")
    return g


@router.get("/insights")
def get_insights(
    limit: int = 10,
    user_id: str = Depends(get_current_user_id),
    eng: ORMAnalyticsEngine = Depends(_engine),
) -> Any:
    return {"insights": eng.get_insights(user_id, limit)}


# ---------------------------------------------------------------------------
# Token-bound path aliases for the legacy SvelteKit client, which calls
# /analytics/{metrics,trends,goals,insights}/{user_id}. The path id is ignored
# and the authenticated user's own analytics are served — a path id can no
# longer read another user's metrics, trends, goals or insights.
# ---------------------------------------------------------------------------


@router.get("/metrics/{path_user_id}")
def get_metrics_by_path(
    path_user_id: str,
    time_range: str = "month",
    user_id: str = Depends(get_current_user_id),
    eng: ORMAnalyticsEngine = Depends(_engine),
) -> Any:
    del path_user_id
    return eng.get_metrics(user_id, time_range)


@router.get("/trends/{path_user_id}")
def get_trends_by_path(
    path_user_id: str,
    metric: str = "duration",
    user_id: str = Depends(get_current_user_id),
    eng: ORMAnalyticsEngine = Depends(_engine),
) -> Any:
    del path_user_id
    return eng.get_trends(user_id, metric)


@router.get("/goals/{path_user_id}")
def get_goals_by_path(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMAnalyticsEngine = Depends(_engine),
) -> Any:
    del path_user_id
    return {"goals": eng.get_goals(user_id)}


@router.get("/insights/{path_user_id}")
def get_insights_by_path(
    path_user_id: str,
    limit: int = 10,
    user_id: str = Depends(get_current_user_id),
    eng: ORMAnalyticsEngine = Depends(_engine),
) -> Any:
    del path_user_id
    return {"insights": eng.get_insights(user_id, limit)}


@router.post("/insights/{insight_id}/dismiss")
def dismiss_insight(
    insight_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMAnalyticsEngine = Depends(_engine),
) -> Any:
    ok = eng.dismiss_insight(user_id, insight_id)
    if not ok:
        raise HTTPException(404, "Insight not found")
    return {"dismissed": True}
