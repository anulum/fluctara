# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for analytics, goals, and insights — ORM-backed."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.analytics.engine import SessionRecord
from fluctara.analytics.orm_engine import ORMAnalyticsEngine
from fluctara.db.deps import Session, get_db

router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"])


def _engine(db: Session = Depends(get_db)) -> ORMAnalyticsEngine:
    return ORMAnalyticsEngine(db=db)


class RecordSessionRequest(BaseModel):
    user_id: str = "default"
    protocol_type: str = "instant_calm"
    duration_seconds: int = Field(300, gt=0)
    completed: bool = True
    pre_rating: int | None = None
    post_rating: int | None = None
    biometrics: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)


class CreateGoalRequest(BaseModel):
    user_id: str = "default"
    goal_type: str = "meditation"
    target_value: float = 10.0
    unit: str = "sessions"
    target_days: int = 30


@router.post("/sessions/record")
def record_session(req: RecordSessionRequest, eng: ORMAnalyticsEngine = Depends(_engine)) -> Any:
    rec = SessionRecord(
        session_id=uuid.uuid4().hex[:16],
        user_id=req.user_id,
        protocol_type=req.protocol_type,
        started_at=datetime.now(UTC).isoformat(),
        duration_seconds=req.duration_seconds,
        completed=req.completed,
        pre_rating=req.pre_rating,
        post_rating=req.post_rating,
        biometrics=req.biometrics,
        tags=req.tags,
    )
    return eng.record_session(rec)


@router.get("/metrics/{user_id}")
def get_metrics(
    user_id: str, time_range: str = "month", eng: ORMAnalyticsEngine = Depends(_engine)
) -> Any:
    return eng.get_metrics(user_id, time_range)


@router.get("/history/{user_id}")
def get_history(user_id: str, limit: int = 50, eng: ORMAnalyticsEngine = Depends(_engine)) -> Any:
    return {"sessions": eng.get_history(user_id, limit)}


@router.get("/trends/{user_id}")
def get_trends(
    user_id: str, metric: str = "duration", eng: ORMAnalyticsEngine = Depends(_engine)
) -> Any:
    return eng.get_trends(user_id, metric)


@router.post("/goals")
def create_goal(req: CreateGoalRequest, eng: ORMAnalyticsEngine = Depends(_engine)) -> Any:
    return eng.create_goal(req.user_id, req.goal_type, req.target_value, req.unit)


@router.get("/goals/{user_id}")
def get_goals(user_id: str, eng: ORMAnalyticsEngine = Depends(_engine)) -> Any:
    return {"goals": eng.get_goals(user_id)}


@router.patch("/goals/{user_id}/{goal_id}")
def update_goal(
    user_id: str, goal_id: str, current: float = 0.0, eng: ORMAnalyticsEngine = Depends(_engine)
) -> Any:
    g = eng.update_goal(user_id, goal_id, current)
    if not g:
        raise HTTPException(404, "Goal not found")
    return g


@router.get("/insights/{user_id}")
def get_insights(user_id: str, limit: int = 10, eng: ORMAnalyticsEngine = Depends(_engine)) -> Any:
    return {"insights": eng.get_insights(user_id, limit)}


@router.post("/insights/{user_id}/{insight_id}/dismiss")
def dismiss_insight(
    user_id: str, insight_id: str, eng: ORMAnalyticsEngine = Depends(_engine)
) -> Any:
    ok = eng.dismiss_insight(user_id, insight_id)
    if not ok:
        raise HTTPException(404, "Insight not found")
    return {"dismissed": True}
