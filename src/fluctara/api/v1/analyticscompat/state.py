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
from datetime import UTC, date, datetime, timedelta
from threading import RLock
from typing import Any

from fluctara.db.deps import Session

from .models import (
    InsightPriority,
    InsightType,
    MetricType,
    TimeRange,
    _utc,
)

# ── In-memory stores ────────────────────────────────────────────────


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
}

# ── Safe enum parsers ───────────────────────────────────────────────


def _safe_time_range(value: str) -> TimeRange:
    """Use the monthly window for unknown range names."""
    try:
        return TimeRange(value)
    except ValueError:
        return TimeRange.MONTH


def _safe_metric(value: str) -> MetricType:
    """Use the session count when the metric is unknown."""
    try:
        return MetricType(value)
    except ValueError:
        return MetricType.SESSION_COUNT


# ── Filtering ───────────────────────────────────────────────────────


def _session_start(raw: str | datetime) -> datetime | None:
    """Interpret legacy datetime records and ignore unreadable stored timestamps."""
    try:
        start = datetime.fromisoformat(raw) if isinstance(raw, str) else raw
        return start if start.tzinfo is UTC else _utc(start)
    except (ValueError, OverflowError):
        return None


def _filter_sessions(user_id: str, tr: TimeRange) -> list[dict[str, Any]]:
    """Compare UTC instants before pagination and normalise legacy records on read."""
    with _LOCK:
        sessions = list(_sessions.get(user_id, ()))
    cutoff = (
        None if tr == TimeRange.ALL_TIME else datetime.now(UTC) - timedelta(days=_RANGE_DAYS[tr])
    )
    filtered = []
    for session in sessions:
        raw = session["started_at"]
        start = _session_start(raw)
        if start is None or (cutoff is not None and start < cutoff):
            continue
        if not isinstance(raw, str) or not raw.endswith("+00:00"):
            session = {**session, "started_at": start.isoformat()}
        filtered.append(session)
    return filtered


def _calc_streak(sessions: list[dict[str, Any]]) -> tuple[int, int]:
    """Count runs of distinct UTC dates, including legacy datetime inputs."""
    days = set()
    for raw in {s["started_at"] for s in sessions}:
        start = _session_start(raw)
        if start is not None:
            days.add(start.date().toordinal())
    current = longest = previous = 0
    for day in sorted(days):
        current = current + 1 if day == previous + 1 else 1
        longest = max(longest, current)
        previous = day
    if datetime.now(UTC).date().toordinal() - previous > 1:
        current = 0
    return current, longest


def _duration_stats(sessions: list[dict[str, Any]]) -> dict[str, float]:
    """Aggregate active minutes and completion rates."""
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
    """Average all available ratings and calculate improvement on paired observations only."""
    pre_total = post_total = pre_count = post_count = baseline = change = 0
    for session in sessions:
        pre = session.get("pre_rating")
        post = session.get("post_rating")
        if pre is not None:
            pre_total += pre
            pre_count += 1
        if post is not None:
            post_total += post
            post_count += 1
        if pre is not None and post is not None:
            baseline += pre
            change += post - pre
    avg_pre = pre_total / pre_count if pre_count else 0.0
    avg_post = post_total / post_count if post_count else 0.0
    return {
        "avg_pre": avg_pre,
        "avg_post": avg_post,
        "improvement_rate": change / baseline * 100.0 if baseline else 0.0,
    }


def _favourites(sessions: list[dict[str, Any]]) -> dict[str, list[Any]]:
    """Rank protocols and layers by frequency with deterministic tie breaks."""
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


def _consistency(sessions: list[dict[str, Any]], tr: TimeRange) -> float:
    """Score session frequency over the selected window or retained UTC date span."""
    days = _RANGE_DAYS.get(tr, 1)
    if tr == TimeRange.ALL_TIME and sessions:
        first = min(s["started_at"] for s in sessions)
        days = max(1, (datetime.now(UTC).date() - date.fromisoformat(first[:10])).days + 1)
    return min(100.0, len(sessions) / days * 200.0)


def _metric_value(sessions: list[dict[str, Any]], tr: TimeRange, metric: MetricType) -> float:
    """Compute only the requested series, using the same units as account metrics."""
    if metric == MetricType.SESSION_COUNT:
        return len(sessions)
    if metric == MetricType.TOTAL_DURATION:
        return round(float(sum(s["duration_seconds"] for s in sessions)) / 60.0, 1)
    if metric == MetricType.CONSISTENCY:
        return round(_consistency(sessions, tr), 1)
    if metric == MetricType.ENGAGEMENT:
        return round(_duration_stats(sessions)["completion_rate"], 1)
    if metric == MetricType.EFFECTIVENESS:
        scores = [s["post_rating"] for s in sessions if s.get("post_rating") is not None]
        return round(sum(scores) / len(scores) * 10.0, 1) if scores else 0.0
    return round(_rating_stats(sessions)["improvement_rate"], 1)


def _summary(user_id: str) -> dict[str, dict[str, float]]:
    """Build the four summary windows from one account snapshot and one cutoff clock."""
    now = datetime.now(UTC)
    sessions = _filter_sessions(user_id, TimeRange.ALL_TIME)
    summary: dict[str, dict[str, float]] = {}
    for window in (TimeRange.TODAY, TimeRange.WEEK, TimeRange.MONTH, TimeRange.ALL_TIME):
        items = sessions
        if window != TimeRange.ALL_TIME:
            cutoff = (now - timedelta(days=_RANGE_DAYS[window])).isoformat()
            items = [s for s in sessions if s["started_at"] >= cutoff]
        row: dict[str, float] = {
            "sessions": len(items),
            "minutes": _metric_value(items, window, MetricType.TOTAL_DURATION),
        }
        if window in (TimeRange.WEEK, TimeRange.MONTH):
            row["effectiveness"] = _metric_value(items, window, MetricType.EFFECTIVENESS)
        if window == TimeRange.MONTH:
            row["streak"] = _calc_streak(items)[0]
        if window == TimeRange.ALL_TIME:
            row["longest_streak"] = _calc_streak(items)[1]
        summary[window.value] = row
    return summary


def _calc_metrics(user_id: str, tr: TimeRange) -> dict[str, Any]:
    """Summarise the caller's filtered session snapshots."""
    return _session_metrics(_filter_sessions(user_id, tr), tr)


def _session_metrics(sessions: list[dict[str, Any]], tr: TimeRange) -> dict[str, Any]:
    """Calculate a consistent summary for one snapshot, including retained lifetime data."""
    duration = _duration_stats(sessions)
    ratings = _rating_stats(sessions)
    favourites = _favourites(sessions)
    current_streak, longest_streak = _calc_streak(sessions)
    consistency_score = _consistency(sessions, tr)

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
    """Describe streaks, consistency and paired rating changes from the last month."""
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
