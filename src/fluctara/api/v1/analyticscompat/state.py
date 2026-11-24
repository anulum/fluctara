# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Analytics Compat: In-Memory State & Computation Helpers
"""In-memory state stores and closed-form computation helpers.

All computations are deterministic closed-form heuristics — NOT real
analytics, NOT real ML, NOT real statistical models.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from threading import RLock
from typing import TYPE_CHECKING, Any

from .models import (
    InsightPriority,
    InsightType,
    MetricType,
    TimeRange,
)

# ── In-memory stores ────────────────────────────────────────────────

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

_LOCK = RLock()
_sessions: dict[str, list[dict[str, Any]]] = {}
_goals: dict[str, list[dict[str, Any]]] = {}
_insights: dict[str, list[dict[str, Any]]] = {}

# ── Constants ───────────────────────────────────────────────────────

_RANGE_DAYS: dict[TimeRange, int] = {
    TimeRange.TODAY: 1,
    TimeRange.WEEK: 7,
    TimeRange.MONTH: 30,
    TimeRange.QUARTER: 90,
    TimeRange.YEAR: 365,
    TimeRange.ALL_TIME: 3650,
}

# ── Safe enum parsers ───────────────────────────────────────────────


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


# ── Filtering ───────────────────────────────────────────────────────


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


# ── Streak calculator ───────────────────────────────────────────────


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
    current = 1
    for i in range(len(sorted_days) - 2, -1, -1):
        prev = datetime.fromisoformat(sorted_days[i]).date()
        next_ = datetime.fromisoformat(sorted_days[i + 1]).date()
        if (next_ - prev).days == 1:
            current += 1
        else:
            break
    return current, longest


# ── Aggregation helpers ─────────────────────────────────────────────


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


# ── Composite metric calculation ────────────────────────────────────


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


# ── Insight generator ───────────────────────────────────────────────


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


def forget_session_biometrics(user_id: str, db: Session) -> int:
    """Empty the readings of ``user_id``'s recorded sessions; returns how many changed.

    The sessions stay. They live in process memory, so ``db`` is not needed.
    """
    del db
    changed = 0
    with _LOCK:
        for entry in _sessions.get(user_id, []):
            if entry.get("biometrics"):
                entry["biometrics"] = {}
                changed += 1
    return changed


def erase_user_data(user_id: str) -> int:
    """Erase ``user_id``'s session summaries, goals, and generated insights."""
    removed = 0
    with _LOCK:
        for store in (_sessions, _goals, _insights):
            entries = store.pop(user_id, None)
            if entries is not None:
                removed += len(entries) or 1
    return removed
