# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Analytics Compat: Core Routes
"""Core /api/v3/analytics/* routes — session recording, metrics,
trends, insights, goals, charts, biometrics, leaderboard, export."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from fluctara.api.v1.deps import get_current_user_id, require_same_account
from fluctara.api.v1.privacy import require_biometric_choice

from .models import (
    ChartDataRequest,
    ChartType,
    CreateGoalRequest,
    GoalType,
    MetricType,
    RecordSessionRequest,
    TimeRange,
    UpdateGoalProgressRequest,
)
from .state import (
    _LOCK,
    _calc_metrics,
    _filter_sessions,
    _generate_insights,
    _goals,
    _insights,
    _safe_metric,
    _safe_time_range,
    _sessions,
)

router = APIRouter(prefix="/api/v3/analytics", tags=["analytics-v3"])

#: Most sessions, goals and insights kept per account; the oldest are dropped first.
MAX_ITEMS_PER_ACCOUNT = 10_000


def _append_bounded(
    store: dict[str, list[dict[str, Any]]], user_id: str, items: list[dict[str, Any]]
) -> None:
    """Append ``items`` to the account's list, keeping the most recent; the lock is held."""
    entries = store.setdefault(user_id, [])
    entries.extend(items)
    del entries[:-MAX_ITEMS_PER_ACCOUNT]


def _safe_chart(value: str) -> ChartType:
    """Return the chart type named by ``value``, or a line chart."""
    try:
        return ChartType(value)
    except ValueError:
        return ChartType.LINE


# ── Status ──────────────────────────────────────────────────────────


@router.get("/status")
def analytics_status() -> dict[str, Any]:
    """Return how many accounts, sessions and goals the service holds."""
    with _LOCK:
        total_sessions = sum(len(v) for v in _sessions.values())
        total_goals = sum(len(v) for v in _goals.values())
    return {
        "service": "analytics-insights",
        "phase": 46,
        "available": True,
        "users_with_sessions": len(_sessions),
        "total_sessions": total_sessions,
        "total_goals": total_goals,
    }


# ── Sessions ────────────────────────────────────────────────────────


@router.post("/sessions/record")
def record_session(
    request: RecordSessionRequest, caller: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Record a session for the caller; readings in ``biometrics`` need the biometric choice."""
    user_id = require_same_account(request.user_id, caller)
    if request.biometrics:
        require_biometric_choice(user_id)
    session_id = f"sess_{uuid.uuid4().hex[:12]}"
    entry = {
        "session_id": session_id,
        "user_id": user_id,
        "protocol_type": request.protocol_type,
        "scpn_layers": list(request.scpn_layers),
        "started_at": request.started_at.isoformat(),
        "ended_at": request.ended_at.isoformat(),
        "duration_seconds": request.duration_seconds,
        "completed": request.completed,
        "pre_rating": request.pre_rating,
        "post_rating": request.post_rating,
        "biometrics": dict(request.biometrics),
        "tags": list(request.tags),
        "notes": request.notes,
    }
    with _LOCK:
        _append_bounded(_sessions, user_id, [entry])
    return {"recorded": True, "session_id": session_id, "session": entry}


@router.get("/sessions/history/{user_id}")
def get_session_history(
    user_id: str,
    time_range: str = Query("month"),
    limit: int = Query(100, ge=1, le=500),
    caller: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the caller's most recent sessions in a time range."""
    require_same_account(user_id, caller)
    tr = _safe_time_range(time_range)
    sessions = _filter_sessions(user_id, tr)
    sessions = sorted(sessions, key=lambda s: s["started_at"], reverse=True)[:limit]
    return {
        "user_id": user_id,
        "time_range": time_range,
        "count": len(sessions),
        "sessions": sessions,
    }


# ── Metrics ─────────────────────────────────────────────────────────


@router.get("/metrics/{user_id}")
def get_user_metrics(
    user_id: str,
    time_range: str = Query("month"),
    caller: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the caller's metrics for a time range."""
    require_same_account(user_id, caller)
    tr = _safe_time_range(time_range)
    metrics = _calc_metrics(user_id, tr)
    return {"user_id": user_id, "time_range": time_range, "metrics": metrics}


@router.get("/metrics/{user_id}/summary")
def get_metrics_summary(user_id: str, caller: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return the caller's session counts and minutes today, this week, month and ever."""
    require_same_account(user_id, caller)
    today = _calc_metrics(user_id, TimeRange.TODAY)
    week = _calc_metrics(user_id, TimeRange.WEEK)
    month = _calc_metrics(user_id, TimeRange.MONTH)
    all_time = _calc_metrics(user_id, TimeRange.ALL_TIME)
    return {
        "user_id": user_id,
        "summary": {
            "today": {
                "sessions": today["total_sessions"],
                "minutes": today["total_duration_minutes"],
            },
            "week": {
                "sessions": week["total_sessions"],
                "minutes": week["total_duration_minutes"],
                "effectiveness": week["effectiveness_score"],
            },
            "month": {
                "sessions": month["total_sessions"],
                "minutes": month["total_duration_minutes"],
                "effectiveness": month["effectiveness_score"],
                "streak": month["current_streak"],
            },
            "all_time": {
                "sessions": all_time["total_sessions"],
                "minutes": all_time["total_duration_minutes"],
                "longest_streak": all_time["longest_streak"],
            },
        },
    }


# ── Trends ──────────────────────────────────────────────────────────


@router.get("/trends/{user_id}")
def analyse_trends(
    user_id: str,
    metric: str = Query("session_count"),
    time_range: str = Query("month"),
    caller: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the caller's sessions per day and the change from first to last day."""
    require_same_account(user_id, caller)
    tr = _safe_time_range(time_range)
    _safe_metric(metric)
    sessions = _filter_sessions(user_id, tr)
    buckets: dict[str, float] = {}
    for s in sessions:
        started = s["started_at"]
        day = (
            datetime.fromisoformat(started).date().isoformat()
            if isinstance(started, str)
            else started.date().isoformat()
        )
        buckets[day] = buckets.get(day, 0.0) + 1.0
    points = sorted(buckets.items())
    if len(points) >= 2:
        first = points[0][1]
        last = points[-1][1]
        trend_percent = ((last - first) / first * 100.0) if first else 0.0
        direction = (
            "increasing" if trend_percent > 5 else "decreasing" if trend_percent < -5 else "stable"
        )
    else:
        trend_percent = 0.0
        direction = "stable"
    return {
        "user_id": user_id,
        "metric": metric,
        "time_range": time_range,
        "trend": {
            "direction": direction,
            "percent_change": round(trend_percent, 1),
            "data_points": [{"date": d, "value": round(v, 2)} for d, v in points],
            "prediction_7d": round(points[-1][1] * 1.05, 2) if points else None,
            "prediction_30d": round(points[-1][1] * 1.15, 2) if points else None,
        },
    }


# ── Insights ────────────────────────────────────────────────────────


@router.get("/insights/{user_id}")
def get_insights(
    user_id: str,
    include_dismissed: bool = Query(False),
    caller: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the caller's insights, without dismissed ones by default."""
    require_same_account(user_id, caller)
    with _LOCK:
        insights = list(_insights.get(user_id, ()))
    if not include_dismissed:
        insights = [i for i in insights if not i.get("dismissed")]
    return {"user_id": user_id, "count": len(insights), "insights": insights}


@router.post("/insights/{user_id}/generate")
def generate_insights_route(
    user_id: str, caller: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Generate insights from the caller's sessions and keep them."""
    require_same_account(user_id, caller)
    new = _generate_insights(user_id)
    with _LOCK:
        _append_bounded(_insights, user_id, new)
    return {
        "user_id": user_id,
        "generated": len(new),
        "insights": [
            {
                "insight_id": i["insight_id"],
                "type": i["type"],
                "priority": i["priority"],
                "title": i["title"],
                "description": i["description"],
            }
            for i in new
        ],
    }


@router.post("/insights/{user_id}/dismiss/{insight_id}")
def dismiss_insight(
    user_id: str, insight_id: str, caller: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Dismiss one of the caller's insights."""
    require_same_account(user_id, caller)
    with _LOCK:
        items = _insights.get(user_id, [])
        for item in items:
            if item["insight_id"] == insight_id:
                item["dismissed"] = True
                return {"dismissed": True, "insight_id": insight_id}
    raise HTTPException(404, "Insight not found")


# ── Goals ───────────────────────────────────────────────────────────


@router.post("/goals")
def create_goal(
    request: CreateGoalRequest, caller: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Create a goal for the caller."""
    user_id = require_same_account(request.user_id, caller)
    try:
        goal_type = GoalType(request.goal_type)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid goal type: {request.goal_type}") from exc
    goal_id = f"goal_{uuid.uuid4().hex[:12]}"
    goal: dict[str, Any] = {
        "goal_id": goal_id,
        "user_id": user_id,
        "goal_type": goal_type.value,
        "target_value": request.target_value,
        "current_value": 0.0,
        "unit": request.unit,
        "start_date": datetime.now(UTC).isoformat(),
        "target_date": request.target_date.isoformat(),
        "active": True,
    }
    with _LOCK:
        _append_bounded(_goals, user_id, [goal])
    return {"created": True, "goal": goal}


@router.get("/goals/{user_id}")
def get_goals(
    user_id: str,
    active_only: bool = Query(True),
    caller: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the caller's goals, active ones by default."""
    require_same_account(user_id, caller)
    with _LOCK:
        goals = list(_goals.get(user_id, ()))
    if active_only:
        goals = [g for g in goals if g.get("active", True)]
    return {"user_id": user_id, "count": len(goals), "goals": goals}


@router.patch("/goals/{user_id}/{goal_id}")
def update_goal_progress(
    user_id: str,
    goal_id: str,
    request: UpdateGoalProgressRequest,
    caller: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Set progress on one of the caller's goals; reaching the target completes it."""
    require_same_account(user_id, caller)
    with _LOCK:
        for goal in _goals.get(user_id, []):
            if goal["goal_id"] == goal_id:
                goal["current_value"] = request.current_value
                if goal["target_value"] > 0 and goal["current_value"] >= goal["target_value"]:
                    goal["active"] = False
                return {"updated": True, "goal": goal}
    raise HTTPException(404, "Goal not found")


# ── Charts ──────────────────────────────────────────────────────────


@router.post("/charts")
def generate_chart_data(
    request: ChartDataRequest, caller: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Build chart data from the caller's sessions per day."""
    user_id = require_same_account(request.user_id, caller)
    chart_type = _safe_chart(request.chart_type)
    metric = _safe_metric(request.metric)
    tr = _safe_time_range(request.time_range)
    sessions = _filter_sessions(user_id, tr)
    buckets: dict[str, float] = {}
    for s in sessions:
        started = s["started_at"]
        day = (
            datetime.fromisoformat(started).date().isoformat()
            if isinstance(started, str)
            else started.date().isoformat()
        )
        if metric == MetricType.SESSION_COUNT:
            buckets[day] = buckets.get(day, 0.0) + 1.0
        else:
            buckets[day] = buckets.get(day, 0.0) + (s.get("duration_seconds", 0) / 60.0)
    labels = sorted(buckets.keys())
    values = [buckets[d] for d in labels]
    return {
        "chart_type": chart_type.value,
        "title": f"{metric.value} over {tr.value}",
        "labels": labels,
        "datasets": [{"label": metric.value, "data": values}],
        "options": {"responsive": True},
    }


@router.get("/charts/available")
def get_available_charts() -> dict[str, Any]:
    """List chart types, metrics and time ranges."""
    return {
        "chart_types": [c.value for c in ChartType],
        "metrics": [m.value for m in MetricType],
        "time_ranges": [t.value for t in TimeRange],
    }


# ── Biometrics ──────────────────────────────────────────────────────


@router.get("/biometrics/{user_id}")
def get_biometric_summary(
    user_id: str,
    time_range: str = Query("month"),
    caller: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Compare biometrics of the caller's first and last session in a time range."""
    require_same_account(user_id, caller)
    tr = _safe_time_range(time_range)
    sessions = _filter_sessions(user_id, tr)
    if len(sessions) >= 2:
        first_bio = sessions[0].get("biometrics", {})
        last_bio = sessions[-1].get("biometrics", {})

        def _delta(key: str) -> float:
            """Return the percentage change of ``key`` from the first to the last session."""
            before = float(first_bio.get(key, 0.0))
            after = float(last_bio.get(key, 0.0))
            if before == 0.0:
                return 0.0
            return (after - before) / before * 100.0

        summary = {
            "hrv_improvement_percent": round(_delta("hrv"), 1),
            "resting_hr_change_percent": round(_delta("resting_hr"), 1),
            "sleep_quality_change_percent": round(_delta("sleep_quality"), 1),
            "stress_reduction_percent": round(-_delta("stress"), 1),
            "focus_improvement_percent": round(_delta("focus"), 1),
            "coherence_improvement_percent": round(_delta("coherence"), 1),
        }
    else:
        summary = {
            "hrv_improvement_percent": 0.0,
            "resting_hr_change_percent": 0.0,
            "sleep_quality_change_percent": 0.0,
            "stress_reduction_percent": 0.0,
            "focus_improvement_percent": 0.0,
            "coherence_improvement_percent": 0.0,
        }
    return {"user_id": user_id, "time_range": time_range, "biometrics": summary}


# ── Leaderboard ─────────────────────────────────────────────────────


@router.get("/leaderboard")
def get_leaderboard(
    metric: str = Query("session_count"),
    time_range: str = Query("month"),
    limit: int = Query(10, ge=1, le=100),
) -> dict[str, Any]:
    """Rank accounts by a metric, showing only the first three characters of each id."""
    tr = _safe_time_range(time_range)
    m = _safe_metric(metric)
    entries: list[dict[str, Any]] = []
    with _LOCK:
        user_ids = list(_sessions.keys())
    for user_id in user_ids:
        metrics = _calc_metrics(user_id, tr)
        if m == MetricType.SESSION_COUNT:
            value = metrics["total_sessions"]
        elif m == MetricType.TOTAL_DURATION:
            value = metrics["total_duration_minutes"]
        elif m == MetricType.EFFECTIVENESS:
            value = metrics["effectiveness_score"]
        elif m == MetricType.ENGAGEMENT:
            value = metrics["engagement_score"]
        elif m == MetricType.CONSISTENCY:
            value = metrics["consistency_score"]
        else:
            value = metrics["improvement_rate"]
        entries.append(
            {
                "user_id": user_id[:3] + "***",
                "value": value,
            }
        )
    entries.sort(key=lambda e: -float(e["value"]))
    return {
        "metric": metric,
        "time_range": time_range,
        "leaderboard": entries[:limit],
    }


# ── Export ──────────────────────────────────────────────────────────


@router.get("/export/{user_id}")
def export_analytics(
    user_id: str,
    time_range: str = Query("month"),
    format: str = Query("json"),
    caller: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Export the caller's metrics, sessions, insights and goals."""
    require_same_account(user_id, caller)
    tr = _safe_time_range(time_range)
    metrics = _calc_metrics(user_id, tr)
    sessions = _filter_sessions(user_id, tr)
    with _LOCK:
        insights = list(_insights.get(user_id, ()))
        goals = list(_goals.get(user_id, ()))
    return {
        "user_id": user_id,
        "exported_at": datetime.now(UTC).isoformat(),
        "time_range": time_range,
        "format": format,
        "metrics": {
            "total_sessions": metrics["total_sessions"],
            "total_duration_minutes": metrics["total_duration_minutes"],
            "effectiveness_score": metrics["effectiveness_score"],
            "engagement_score": metrics["engagement_score"],
            "consistency_score": metrics["consistency_score"],
            "improvement_rate": metrics["improvement_rate"],
        },
        "sessions": sessions,
        "insights": insights,
        "goals": goals,
    }
