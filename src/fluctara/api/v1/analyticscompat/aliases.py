# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Analytics Compat: User Alias Routes
"""Alias routes under /api/v3/analytics/users/{user_id}/* that
delegate to the corresponding core handlers."""

from __future__ import annotations

from typing import Any

from fastapi import Query

from .models import TimeRange
from .routes import (
    export_analytics,
    get_goals,
    get_insights,
    get_metrics_summary,
    get_session_history,
    get_user_metrics,
    router,
)
from .state import _calc_metrics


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
