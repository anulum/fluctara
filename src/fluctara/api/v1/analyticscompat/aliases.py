# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Analytics Compat: User Alias Routes
"""Delegate user-specific analytics aliases to the core handlers.

Routes under /api/v3/analytics/users/{user_id}/* reuse the core analytics handlers.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any

from fastapi import Depends, Query

from fluctara.api.v1.deps import get_current_user_id, require_same_account
from fluctara.api.v1.plan_access import visible_since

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
    caller: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Alias of ``/metrics/{user_id}``."""
    return get_user_metrics(user_id, time_range, caller)


@router.get("/users/{user_id}/goals")
def user_goals_alias(user_id: str, caller: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Alias of ``/goals/{user_id}`` (active goals)."""
    return get_goals(user_id, True, caller)


@router.get("/users/{user_id}/insights")
def user_insights_alias(
    user_id: str,
    include_dismissed: bool = Query(False),
    caller: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Alias of ``/insights/{user_id}``."""
    return get_insights(user_id, include_dismissed, caller)


@router.get("/users/{user_id}/sessions")
def user_sessions_alias(
    user_id: str,
    time_range: str = Query("month"),
    limit: int = Query(50, ge=1, le=500),
    caller: str = Depends(get_current_user_id),
    since: Annotated[datetime | None, Depends(visible_since)] = None,
) -> dict[str, Any]:
    """Alias of ``/sessions/history/{user_id}`` with 50 sessions by default."""
    return get_session_history(user_id, time_range, limit, caller, since)


@router.get("/users/{user_id}/export")
def user_export_alias(
    user_id: str,
    format: str = Query("json"),
    time_range: str = Query("month"),
    caller: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Alias of ``/export/{user_id}``."""
    return export_analytics(user_id, time_range, format, caller)


@router.get("/users/{user_id}/statistics")
def user_statistics_alias(
    user_id: str, caller: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Alias of ``/metrics/{user_id}/summary``."""
    return get_metrics_summary(user_id, caller)


@router.get("/users/{user_id}/frequency-distribution")
def user_frequency_distribution(
    user_id: str, caller: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Return the caller's average sessions per day and week this month and streaks."""
    require_same_account(user_id, caller)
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
