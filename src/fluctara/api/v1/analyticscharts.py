# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Analytics Charts
"""REST endpoints for analytics charts and dashboard summaries."""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db

if TYPE_CHECKING:
    from fluctara.analytics.orm_session_analytics import ORMSessionAnalytics

router = APIRouter(prefix="/api/v1/analytics", tags=["analytics"])


def _lazy_engine(db: Session = Depends(get_db)) -> ORMSessionAnalytics:
    """Build a request-scoped analytics store bound to the current DB session."""
    from fluctara.analytics.orm_session_analytics import ORMSessionAnalytics

    return ORMSessionAnalytics(db=db)


class ChartDataRequest(BaseModel):
    """Request parameters for generating time-bucketed session chart data."""

    chart_type: str = Field("line", pattern="^(line|bar|area)$")
    metric: str = Field(
        "session_count",
        pattern="^(session_count|total_duration|avg_duration|completion_rate)$",
    )
    time_range: str = Field("month", pattern="^(today|week|month|all)$")


def _range_start(time_range: str) -> datetime | None:
    now = datetime.now(UTC)
    if time_range == "today":
        return now - timedelta(days=1)
    if time_range == "week":
        return now - timedelta(days=7)
    if time_range == "month":
        return now - timedelta(days=30)
    return None


def _filter_sessions(
    sessions: list[dict[str, Any]],
    time_range: str,
) -> list[dict[str, Any]]:
    start = _range_start(time_range)
    if start is None:
        return sessions
    filtered: list[dict[str, Any]] = []
    for session in sessions:
        started_at = session.get("started_at")
        if not isinstance(started_at, str):
            continue
        try:
            started = datetime.fromisoformat(started_at)
        except ValueError:
            continue
        if started.tzinfo is None:
            started = started.replace(tzinfo=UTC)
        if started >= start:
            filtered.append(session)
    return filtered


def _chart_from_sessions(
    sessions: list[dict[str, Any]],
    metric: str,
    chart_type: str,
    time_range: str,
) -> dict[str, Any]:
    buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for session in sessions:
        started_at = session.get("started_at")
        if isinstance(started_at, str):
            try:
                started = datetime.fromisoformat(started_at)
            except ValueError:
                continue
        elif isinstance(started_at, datetime):
            started = started_at
        else:
            continue
        buckets[started.date().isoformat()].append(session)

    labels = sorted(buckets)
    values: list[float] = []
    for label in labels:
        bucket_sessions = buckets[label]
        if metric == "session_count":
            values.append(float(len(bucket_sessions)))
        elif metric == "total_duration":
            values.append(float(sum(s.get("duration_seconds", 0) for s in bucket_sessions) / 60.0))
        elif metric == "avg_duration":
            total = sum(s.get("duration_seconds", 0) for s in bucket_sessions)
            values.append(float(total / max(1, len(bucket_sessions)) / 60.0))
        elif metric == "completion_rate":
            completed = [s for s in bucket_sessions if s.get("completed")]
            values.append(float(len(completed) / max(1, len(bucket_sessions))))
        else:
            values.append(0.0)

    return {
        "chart_type": chart_type,
        "title": f"{metric} over {time_range}",
        "labels": labels,
        "datasets": [{"label": metric, "data": values}],
        "options": {"responsive": True},
    }


@router.post("/charts")
def generate_chart_data(
    request: ChartDataRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSessionAnalytics = Depends(_lazy_engine),
) -> Any:
    """Generate date-bucketed chart data for the caller's session history."""
    sessions = eng.get_history(user_id, limit=500)
    filtered = _filter_sessions(sessions, request.time_range)
    return _chart_from_sessions(filtered, request.metric, request.chart_type, request.time_range)


@router.get("/charts/available")
def get_available_charts() -> dict[str, Any]:
    """List supported chart types, metrics, and time ranges."""
    return {
        "chart_types": ["line", "bar", "area"],
        "metrics": [
            "session_count",
            "total_duration",
            "avg_duration",
            "completion_rate",
        ],
        "time_ranges": ["today", "week", "month", "all"],
    }


# The standalone client calls /analytics/users/{user_id}/... for its own
# analytics. The path id is a read-leak — these expose private per-user history,
# goals and insights — so it is ignored and the caller's own (token) identity is
# served. The {path_user_id} segment is kept only for URL-shape compatibility.
@router.get("/users/{path_user_id}/metrics")
def user_metrics_alias(
    path_user_id: str,
    time_range: str = "month",
    user_id: str = Depends(get_current_user_id),
    eng: ORMSessionAnalytics = Depends(_lazy_engine),
) -> dict[str, Any]:
    """Return aggregate metrics for the authenticated caller."""
    del path_user_id
    return {"metrics": eng.get_metrics(user_id, time_range)}


@router.get("/users/{path_user_id}/goals")
def user_goals_alias(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSessionAnalytics = Depends(_lazy_engine),
) -> dict[str, Any]:
    """List practice goals for the authenticated caller."""
    del path_user_id
    goals = eng.get_goals(user_id)
    return {"user_id": user_id, "count": len(goals), "goals": goals}


@router.get("/users/{path_user_id}/insights")
def user_insights_alias(
    path_user_id: str,
    limit: int = Query(10, ge=1, le=50),
    user_id: str = Depends(get_current_user_id),
    eng: ORMSessionAnalytics = Depends(_lazy_engine),
) -> dict[str, Any]:
    """List generated insights for the authenticated caller."""
    del path_user_id
    insights = eng.get_insights(user_id, limit)
    return {"user_id": user_id, "count": len(insights), "insights": insights}


@router.get("/users/{path_user_id}/sessions")
def user_sessions_alias(
    path_user_id: str,
    limit: int = Query(50, ge=1, le=500),
    user_id: str = Depends(get_current_user_id),
    eng: ORMSessionAnalytics = Depends(_lazy_engine),
) -> dict[str, Any]:
    """List recent sessions for the authenticated caller."""
    del path_user_id
    sessions = eng.get_history(user_id, limit)
    return {"user_id": user_id, "count": len(sessions), "sessions": sessions}


@router.get("/users/{path_user_id}/export")
def user_export_alias(
    path_user_id: str,
    format: str = Query("json"),
    time_range: str = "month",
    user_id: str = Depends(get_current_user_id),
    eng: ORMSessionAnalytics = Depends(_lazy_engine),
) -> dict[str, Any]:
    """Export metrics, sessions, goals, and insights for the authenticated caller."""
    del path_user_id
    sessions = eng.get_history(user_id, limit=500)
    return {
        "user_id": user_id,
        "format": format,
        "time_range": time_range,
        "metrics": eng.get_metrics(user_id, time_range),
        "sessions": sessions,
        "goals": eng.get_goals(user_id),
        "insights": eng.get_insights(user_id, 10),
    }


@router.get("/users/{path_user_id}/statistics")
def user_statistics_alias(
    path_user_id: str,
    time_range: str = "month",
    user_id: str = Depends(get_current_user_id),
    eng: ORMSessionAnalytics = Depends(_lazy_engine),
) -> dict[str, Any]:
    """Return aggregate metrics and chronological trends for the authenticated caller."""
    del path_user_id
    metrics = eng.get_metrics(user_id, time_range)
    trends = eng.get_trends(user_id)
    return {"user_id": user_id, "metrics": metrics, "trends": trends}


@router.get("/users/{path_user_id}/frequency-distribution")
def user_frequency_distribution(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSessionAnalytics = Depends(_lazy_engine),
) -> dict[str, Any]:
    """Return daily and weekly session frequency averages for the authenticated caller."""
    del path_user_id
    sessions = eng.get_history(user_id, limit=500)
    total = len(sessions)
    return {
        "user_id": user_id,
        "distribution": {
            "daily_avg": round(total / 30.0, 2) if total else 0.0,
            "weekly_avg": round(total / 4.3, 2) if total else 0.0,
            "total_sessions": total,
        },
    }
