# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Analytics & Insights Standalone Compatibility (Batch C)
"""Standalone-compatible /api/v3/analytics/* routes.

Ports the ~24 routes exposed by `add_phase46_endpoints.py` in the CCW
standalone application — session recording, metric calculation,
trend analysis, insight generation, goal tracking, chart data
generation, biometric summary, leaderboard, export, and user aliases.

The compat layer maintains deterministic in-memory state for sessions,
goals, insights, and biometric snapshots. Every calculation is
closed-form so the routes behave identically whether or not the
backing ccw_application engine is available.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from threading import RLock
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v3/analytics", tags=["analytics-v3"])


class TimeRange(StrEnum):
    TODAY = "today"
    WEEK = "week"
    MONTH = "month"
    QUARTER = "quarter"
    YEAR = "year"
    ALL_TIME = "all_time"


class MetricType(StrEnum):
    SESSION_COUNT = "session_count"
    TOTAL_DURATION = "total_duration"
    EFFECTIVENESS = "effectiveness"
    ENGAGEMENT = "engagement"
    CONSISTENCY = "consistency"
    IMPROVEMENT_RATE = "improvement_rate"


class ChartType(StrEnum):
    LINE = "line"
    BAR = "bar"
    AREA = "area"
    HEATMAP = "heatmap"


class GoalType(StrEnum):
    SESSIONS_PER_WEEK = "sessions_per_week"
    MINUTES_PER_WEEK = "minutes_per_week"
    STREAK = "streak"
    EFFECTIVENESS = "effectiveness"


class InsightType(StrEnum):
    STREAK_MILESTONE = "streak_milestone"
    CONSISTENCY_ALERT = "consistency_alert"
    EFFECTIVENESS_TREND = "effectiveness_trend"
    PROTOCOL_DISCOVERY = "protocol_discovery"


class InsightPriority(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


_RANGE_DAYS: dict[TimeRange, int] = {
    TimeRange.TODAY: 1,
    TimeRange.WEEK: 7,
    TimeRange.MONTH: 30,
    TimeRange.QUARTER: 90,
    TimeRange.YEAR: 365,
    TimeRange.ALL_TIME: 3650,
}


class RecordSessionRequest(BaseModel):
    user_id: str
    protocol_type: str
    scpn_layers: list[int] = Field(default_factory=list)
    started_at: datetime
    ended_at: datetime
    duration_seconds: int = Field(..., ge=0)
    completed: bool = True
    pre_rating: int | None = Field(None, ge=1, le=10)
    post_rating: int | None = Field(None, ge=1, le=10)
    biometrics: dict[str, Any] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)
    notes: str | None = None


class CreateGoalRequest(BaseModel):
    user_id: str
    goal_type: str
    target_value: float = Field(..., ge=0.0)
    unit: str
    target_date: datetime


class UpdateGoalProgressRequest(BaseModel):
    current_value: float = Field(..., ge=0.0)


class ChartDataRequest(BaseModel):
    user_id: str
    chart_type: str = "line"
    metric: str = "session_count"
    time_range: str = "month"


_LOCK = RLock()
_sessions: dict[str, list[dict[str, Any]]] = {}
_goals: dict[str, list[dict[str, Any]]] = {}
_insights: dict[str, list[dict[str, Any]]] = {}


def _safe_time_range(value: str) -> TimeRange:
    try:
        return TimeRange(value)
    except ValueError:
        return TimeRange.MONTH


def _safe_metric(value: str) -> MetricType:
    try:
        return MetricType(value)
    except ValueError:
        return MetricType.SESSION_COUNT


def _safe_chart(value: str) -> ChartType:
    try:
        return ChartType(value)
    except ValueError:
        return ChartType.LINE


def _range_start(now: datetime, tr: TimeRange) -> datetime:
    return now - timedelta(days=_RANGE_DAYS[tr])


def _filter_sessions(user_id: str, tr: TimeRange) -> list[dict[str, Any]]:
    with _LOCK:
        sessions = list(_sessions.get(user_id, ()))
    now = datetime.now(UTC)
    cutoff = _range_start(now, tr)
    filtered = []
    for s in sessions:
        started = s["started_at"]
        if isinstance(started, str):
            try:
                started = datetime.fromisoformat(started)
            except ValueError:
                continue
        if started.tzinfo is None:
            started = started.replace(tzinfo=UTC)
        if started >= cutoff:
            filtered.append(s)
    return filtered


def _calc_streak(sessions: list[dict[str, Any]]) -> tuple[int, int]:
    """Return (current_streak, longest_streak) in days."""
    if not sessions:
        return 0, 0
    days_seen: set[str] = set()
    for s in sessions:
        started = s["started_at"]
        if isinstance(started, str):
            try:
                started = datetime.fromisoformat(started)
            except ValueError:
                continue
        days_seen.add(started.date().isoformat())
    if not days_seen:
        return 0, 0
    sorted_days = sorted(days_seen)
    longest = 1
    run = 1
    for i in range(1, len(sorted_days)):
        prev = datetime.fromisoformat(sorted_days[i - 1]).date()
        curr = datetime.fromisoformat(sorted_days[i]).date()
        if (curr - prev).days == 1:
            run += 1
            longest = max(longest, run)
        else:
            run = 1
    today = datetime.now(UTC).date()
    last = datetime.fromisoformat(sorted_days[-1]).date()
    if (today - last).days > 1:
        return 0, longest
    # Walk backwards from last
    current = 1
    for i in range(len(sorted_days) - 2, -1, -1):
        prev = datetime.fromisoformat(sorted_days[i]).date()
        next_ = datetime.fromisoformat(sorted_days[i + 1]).date()
        if (next_ - prev).days == 1:
            current += 1
        else:
            break
    return current, longest


def _duration_stats(sessions: list[dict[str, Any]]) -> dict[str, float]:
    total = len(sessions)
    completed = sum(1 for s in sessions if s.get("completed", True))
    total_duration_sec = sum(int(s.get("duration_seconds", 0)) for s in sessions)
    total_minutes = total_duration_sec / 60.0
    return {
        "total_sessions": total,
        "completed_sessions": completed,
        "total_minutes": total_minutes,
        "avg_minutes": total_minutes / total if total else 0.0,
        "completion_rate": (completed / total * 100.0) if total else 0.0,
    }


def _rating_stats(sessions: list[dict[str, Any]]) -> dict[str, float]:
    pre = [s["pre_rating"] for s in sessions if s.get("pre_rating") is not None]
    post = [s["post_rating"] for s in sessions if s.get("post_rating") is not None]
    avg_pre = sum(pre) / len(pre) if pre else 0.0
    avg_post = sum(post) / len(post) if post else 0.0
    return {
        "avg_pre": avg_pre,
        "avg_post": avg_post,
        "improvement_rate": ((avg_post - avg_pre) / avg_pre * 100.0) if avg_pre else 0.0,
    }


def _favourites(sessions: list[dict[str, Any]]) -> dict[str, list[Any]]:
    protocol_counts: dict[str, int] = {}
    layer_counts: dict[int, int] = {}
    for s in sessions:
        protocol_counts[s["protocol_type"]] = protocol_counts.get(s["protocol_type"], 0) + 1
        for layer in s.get("scpn_layers", []):
            layer_counts[layer] = layer_counts.get(layer, 0) + 1
    sorted_protocols = sorted(protocol_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    sorted_layers = sorted(layer_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    return {
        "favorite_protocols": [p for p, _ in sorted_protocols],
        "favorite_layers": [layer for layer, _ in sorted_layers],
    }


def _calc_metrics(user_id: str, tr: TimeRange) -> dict[str, Any]:
    sessions = _filter_sessions(user_id, tr)
    duration = _duration_stats(sessions)
    ratings = _rating_stats(sessions)
    favourites = _favourites(sessions)
    current_streak, longest_streak = _calc_streak(sessions)
    range_days = max(_RANGE_DAYS[tr], 1)
    consistency_score = min(100.0, duration["total_sessions"] / range_days * 100.0 * 2.0)

    return {
        "total_sessions": int(duration["total_sessions"]),
        "completed_sessions": int(duration["completed_sessions"]),
        "total_duration_minutes": round(duration["total_minutes"], 1),
        "avg_duration_minutes": round(duration["avg_minutes"], 1),
        "completion_rate": round(duration["completion_rate"], 1),
        "current_streak": current_streak,
        "longest_streak": longest_streak,
        "effectiveness_score": round(ratings["avg_post"] * 10.0, 1),
        "engagement_score": round(duration["completion_rate"], 1),
        "consistency_score": round(consistency_score, 1),
        "favorite_protocols": favourites["favorite_protocols"],
        "favorite_layers": favourites["favorite_layers"],
        "avg_pre_rating": round(ratings["avg_pre"], 1),
        "avg_post_rating": round(ratings["avg_post"], 1),
        "improvement_rate": round(ratings["improvement_rate"], 1),
    }


# -----------------------------------------------------------------------------
# Routes
# -----------------------------------------------------------------------------


@router.get("/status")
def analytics_status() -> dict[str, Any]:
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


@router.post("/sessions/record")
def record_session(request: RecordSessionRequest) -> dict[str, Any]:
    session_id = f"sess_{uuid.uuid4().hex[:12]}"
    entry = {
        "session_id": session_id,
        "user_id": request.user_id,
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
        _sessions.setdefault(request.user_id, []).append(entry)
    return {"recorded": True, "session_id": session_id, "session": entry}


@router.get("/sessions/history/{user_id}")
def get_session_history(
    user_id: str,
    time_range: str = Query("month"),
    limit: int = Query(100, ge=1, le=500),
) -> dict[str, Any]:
    tr = _safe_time_range(time_range)
    sessions = _filter_sessions(user_id, tr)
    sessions = sorted(sessions, key=lambda s: s["started_at"], reverse=True)[:limit]
    return {
        "user_id": user_id,
        "time_range": time_range,
        "count": len(sessions),
        "sessions": sessions,
    }


@router.get("/metrics/{user_id}")
def get_user_metrics(
    user_id: str,
    time_range: str = Query("month"),
) -> dict[str, Any]:
    tr = _safe_time_range(time_range)
    metrics = _calc_metrics(user_id, tr)
    return {"user_id": user_id, "time_range": time_range, "metrics": metrics}


@router.get("/metrics/{user_id}/summary")
def get_metrics_summary(user_id: str) -> dict[str, Any]:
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


@router.get("/trends/{user_id}")
def analyse_trends(
    user_id: str,
    metric: str = Query("session_count"),
    time_range: str = Query("month"),
) -> dict[str, Any]:
    tr = _safe_time_range(time_range)
    _safe_metric(metric)  # validated but not used explicitly
    sessions = _filter_sessions(user_id, tr)
    # _filter_sessions guarantees parseable timestamps; bucket by day.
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


def _generate_insights(user_id: str) -> list[dict[str, Any]]:
    metrics = _calc_metrics(user_id, TimeRange.MONTH)
    new_insights: list[dict[str, Any]] = []
    if metrics["current_streak"] >= 7:
        new_insights.append(
            {
                "insight_id": f"ins_{uuid.uuid4().hex[:10]}",
                "user_id": user_id,
                "type": InsightType.STREAK_MILESTONE.value,
                "priority": InsightPriority.HIGH.value,
                "title": f"{metrics['current_streak']}-day streak",
                "description": "Great consistency — keep going!",
                "dismissed": False,
                "created_at": datetime.now(UTC).isoformat(),
            }
        )
    if 0 < metrics["total_sessions"] < 5:
        new_insights.append(
            {
                "insight_id": f"ins_{uuid.uuid4().hex[:10]}",
                "user_id": user_id,
                "type": InsightType.CONSISTENCY_ALERT.value,
                "priority": InsightPriority.MEDIUM.value,
                "title": "Build your routine",
                "description": "Aim for 3 sessions per week to see measurable gains.",
                "dismissed": False,
                "created_at": datetime.now(UTC).isoformat(),
            }
        )
    if metrics["improvement_rate"] > 10:
        new_insights.append(
            {
                "insight_id": f"ins_{uuid.uuid4().hex[:10]}",
                "user_id": user_id,
                "type": InsightType.EFFECTIVENESS_TREND.value,
                "priority": InsightPriority.HIGH.value,
                "title": "Positive trend",
                "description": (
                    f"Post-session ratings improved by {metrics['improvement_rate']}%."
                ),
                "dismissed": False,
                "created_at": datetime.now(UTC).isoformat(),
            }
        )
    return new_insights


@router.get("/insights/{user_id}")
def get_insights(
    user_id: str,
    include_dismissed: bool = Query(False),
) -> dict[str, Any]:
    with _LOCK:
        insights = list(_insights.get(user_id, ()))
    if not include_dismissed:
        insights = [i for i in insights if not i.get("dismissed")]
    return {"user_id": user_id, "count": len(insights), "insights": insights}


@router.post("/insights/{user_id}/generate")
def generate_insights_route(user_id: str) -> dict[str, Any]:
    new = _generate_insights(user_id)
    with _LOCK:
        _insights.setdefault(user_id, []).extend(new)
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
def dismiss_insight(user_id: str, insight_id: str) -> dict[str, Any]:
    with _LOCK:
        items = _insights.get(user_id, [])
        for item in items:
            if item["insight_id"] == insight_id:
                item["dismissed"] = True
                return {"dismissed": True, "insight_id": insight_id}
    raise HTTPException(404, "Insight not found")


@router.post("/goals")
def create_goal(request: CreateGoalRequest) -> dict[str, Any]:
    try:
        goal_type = GoalType(request.goal_type)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid goal type: {request.goal_type}") from exc
    goal_id = f"goal_{uuid.uuid4().hex[:12]}"
    goal = {
        "goal_id": goal_id,
        "user_id": request.user_id,
        "goal_type": goal_type.value,
        "target_value": request.target_value,
        "current_value": 0.0,
        "unit": request.unit,
        "start_date": datetime.now(UTC).isoformat(),
        "target_date": request.target_date.isoformat(),
        "active": True,
    }
    with _LOCK:
        _goals.setdefault(request.user_id, []).append(goal)
    return {"created": True, "goal": goal}


@router.get("/goals/{user_id}")
def get_goals(user_id: str, active_only: bool = Query(True)) -> dict[str, Any]:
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
) -> dict[str, Any]:
    with _LOCK:
        for goal in _goals.get(user_id, []):
            if goal["goal_id"] == goal_id:
                goal["current_value"] = request.current_value
                if goal["target_value"] > 0 and goal["current_value"] >= goal["target_value"]:
                    goal["active"] = False
                return {"updated": True, "goal": goal}
    raise HTTPException(404, "Goal not found")


@router.post("/charts")
def generate_chart_data(request: ChartDataRequest) -> dict[str, Any]:
    chart_type = _safe_chart(request.chart_type)
    metric = _safe_metric(request.metric)
    tr = _safe_time_range(request.time_range)
    sessions = _filter_sessions(request.user_id, tr)
    # _filter_sessions guarantees parseable timestamps; bucket by day.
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
    return {
        "chart_types": [c.value for c in ChartType],
        "metrics": [m.value for m in MetricType],
        "time_ranges": [t.value for t in TimeRange],
    }


@router.get("/biometrics/{user_id}")
def get_biometric_summary(
    user_id: str,
    time_range: str = Query("month"),
) -> dict[str, Any]:
    tr = _safe_time_range(time_range)
    sessions = _filter_sessions(user_id, tr)
    # Pull first and last biometric snapshots for delta calculation
    if len(sessions) >= 2:
        first_bio = sessions[0].get("biometrics", {})
        last_bio = sessions[-1].get("biometrics", {})

        def _delta(key: str) -> float:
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


@router.get("/leaderboard")
def get_leaderboard(
    metric: str = Query("session_count"),
    time_range: str = Query("month"),
    limit: int = Query(10, ge=1, le=100),
) -> dict[str, Any]:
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
                "user_id": user_id[:3] + "***",  # anonymised
                "value": value,
            }
        )
    entries.sort(key=lambda e: -float(e["value"]))
    return {
        "metric": metric,
        "time_range": time_range,
        "leaderboard": entries[:limit],
    }


@router.get("/export/{user_id}")
def export_analytics(
    user_id: str,
    time_range: str = Query("month"),
    format: str = Query("json"),
) -> dict[str, Any]:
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


# -----------------------------------------------------------------------------
# User aliases
# -----------------------------------------------------------------------------


@router.get("/users/{user_id}/metrics")
def user_metrics_alias(
    user_id: str,
    time_range: str = Query("month"),
) -> dict[str, Any]:
    return get_user_metrics(user_id, time_range)


@router.get("/users/{user_id}/goals")
def user_goals_alias(user_id: str) -> dict[str, Any]:
    return get_goals(user_id, True)


@router.get("/users/{user_id}/insights")
def user_insights_alias(
    user_id: str,
    include_dismissed: bool = Query(False),
) -> dict[str, Any]:
    return get_insights(user_id, include_dismissed)


@router.get("/users/{user_id}/sessions")
def user_sessions_alias(
    user_id: str,
    time_range: str = Query("month"),
    limit: int = Query(50, ge=1, le=500),
) -> dict[str, Any]:
    return get_session_history(user_id, time_range, limit)


@router.get("/users/{user_id}/export")
def user_export_alias(
    user_id: str,
    format: str = Query("json"),
    time_range: str = Query("month"),
) -> dict[str, Any]:
    return export_analytics(user_id, time_range, format)


@router.get("/users/{user_id}/statistics")
def user_statistics_alias(user_id: str) -> dict[str, Any]:
    return get_metrics_summary(user_id)


@router.get("/users/{user_id}/frequency-distribution")
def user_frequency_distribution(user_id: str) -> dict[str, Any]:
    metrics = _calc_metrics(user_id, TimeRange.MONTH)
    total = metrics["total_sessions"]
    return {
        "user_id": user_id,
        "distribution": {
            "daily_avg": round(total / 30.0, 2) if total else 0.0,
            "weekly_avg": round(total / 4.3, 2) if total else 0.0,
            "total_sessions": total,
            "longest_streak": metrics["longest_streak"],
            "current_streak": metrics["current_streak"],
        },
    }
