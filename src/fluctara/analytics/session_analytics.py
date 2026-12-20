# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session Analytics
"""Session analytics: metrics, goals, trends, personalised insights.

Rust path: _calc_streak → py_compute_streak (4.5µs/365 days),
py_ewma (exponentially weighted moving average),
py_sma (simple moving average),
py_std_dev (standard deviation),
py_linear_predict (linear extrapolation forecast).
"""

from __future__ import annotations

import statistics
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from fluctara_engine import (
        py_compute_streak as _rust_streak,
    )
    from fluctara_engine import (
        py_ewma as _rust_ewma,
    )
    from fluctara_engine import (
        py_linear_predict as _rust_linear_predict,
    )
    from fluctara_engine import (
        py_sma as _rust_sma,
    )
    from fluctara_engine import (
        py_std_dev as _rust_std_dev,
    )
else:
    try:
        from fluctara_engine import (
            py_compute_streak as _rust_streak,
        )
        from fluctara_engine import (
            py_ewma as _rust_ewma,
        )
        from fluctara_engine import (
            py_linear_predict as _rust_linear_predict,
        )
        from fluctara_engine import (
            py_sma as _rust_sma,
        )
        from fluctara_engine import (
            py_std_dev as _rust_std_dev,
        )
    except ImportError:
        _rust_streak = None
        _rust_ewma = None
        _rust_linear_predict = None
        _rust_sma = None
        _rust_std_dev = None

_HAS_RUST = _rust_streak is not None


class MetricType(StrEnum):
    """Named session analytics metrics."""

    SESSION_COUNT = "session_count"
    TOTAL_DURATION = "total_duration"
    AVG_DURATION = "avg_duration"
    COMPLETION_RATE = "completion_rate"
    STREAK_DAYS = "streak_days"
    EFFECTIVENESS = "effectiveness"
    ENGAGEMENT = "engagement"
    CONSISTENCY = "consistency"


class TimeRange(StrEnum):
    """Supported reporting time windows."""

    TODAY = "today"
    WEEK = "week"
    MONTH = "month"
    QUARTER = "quarter"
    YEAR = "year"
    ALL_TIME = "all_time"


class InsightType(StrEnum):
    """Categories of generated user insights."""

    TREND = "trend"
    RECOMMENDATION = "recommendation"
    ACHIEVEMENT = "achievement"
    WARNING = "warning"
    MILESTONE = "milestone"


class GoalType(StrEnum):
    """Supported practice goal domains."""

    SLEEP = "sleep"
    FOCUS = "focus"
    RELAXATION = "relaxation"
    MEDITATION = "meditation"
    STRESS_REDUCTION = "stress_reduction"
    COGNITIVE = "cognitive"
    PAIN_MANAGEMENT = "pain_management"


@dataclass
class SessionRecord:
    """Single completed or partial practice session for analytics aggregation."""

    session_id: str
    user_id: str
    protocol_type: str
    started_at: str
    duration_seconds: int
    completed: bool
    pre_rating: int | None = None
    post_rating: int | None = None
    biometrics: dict[str, Any] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)


@dataclass
class Goal:
    """User-defined practice target and progress tracker."""

    goal_id: str
    user_id: str
    goal_type: str
    target_value: float
    current_value: float = 0.0
    unit: str = "sessions"
    start_date: str = ""
    target_date: str = ""
    achieved: bool = False


@dataclass
class Insight:
    """Generated milestone or adherence notice for a user."""

    insight_id: str
    user_id: str
    insight_type: str
    title: str
    description: str
    priority: str = "medium"
    action_items: list[str] = field(default_factory=list)
    created_at: str = ""
    dismissed: bool = False


class SessionAnalytics:
    """In-memory session metrics, trend analysis, goals, and user insights."""

    def __init__(self) -> None:
        """Initialise empty per-user session, goal, and insight stores."""
        self._sessions: dict[str, list[SessionRecord]] = {}
        self._goals: dict[str, list[Goal]] = {}
        self._insights: dict[str, list[Insight]] = {}

    def record_session(self, rec: SessionRecord) -> dict[str, Any]:
        """Record one session for ``rec.user_id`` and generate triggered insights."""
        self._sessions.setdefault(rec.user_id, []).append(rec)
        self._generate_insights(rec)
        return {"recorded": True, "session_id": rec.session_id}

    def get_metrics(self, user_id: str, time_range: str = "month") -> dict[str, Any]:
        """Summarise ``user_id``'s sessions within ``time_range``."""
        sessions = self._filter_by_range(user_id, time_range)
        if not sessions:
            return self._empty_metrics(user_id, time_range)

        total = len(sessions)
        completed = [s for s in sessions if s.completed]
        durations = [s.duration_seconds for s in sessions]
        pre = [s.pre_rating for s in sessions if s.pre_rating is not None]
        post = [s.post_rating for s in sessions if s.post_rating is not None]

        return {
            "user_id": user_id,
            "time_range": time_range,
            "total_sessions": total,
            "completed_sessions": len(completed),
            "total_duration_min": round(sum(durations) / 60, 1),
            "avg_duration_min": round(statistics.mean(durations) / 60, 1),
            "completion_rate": round(len(completed) / total, 2),
            "streak_days": self._calc_streak(user_id),
            "avg_pre_rating": round(statistics.mean(pre), 1) if pre else None,
            "avg_post_rating": round(statistics.mean(post), 1) if post else None,
            "improvement_rate": round(statistics.mean(post) - statistics.mean(pre), 2)
            if pre and post
            else None,
            "favorite_protocols": self._top_protocols(sessions),
        }

    def get_history(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        """Return up to ``limit`` most recent session records for ``user_id``."""
        sessions = self._sessions.get(user_id, [])
        return [
            asdict(s) for s in sorted(sessions, key=lambda s: s.started_at, reverse=True)[:limit]
        ]

    def get_trends(self, user_id: str, metric: str = "duration") -> dict[str, Any]:
        """Compare the first and second halves of ``user_id``'s recorded sessions."""
        sessions = self._sessions.get(user_id, [])
        if len(sessions) < 2:
            return {"metric": metric, "direction": "stable", "change_pct": 0.0, "data_points": []}

        half = len(sessions) // 2
        first_half = sessions[:half]
        second_half = sessions[half:]

        if metric == "duration":
            v1 = statistics.mean(s.duration_seconds for s in first_half)
            v2 = statistics.mean(s.duration_seconds for s in second_half)
        else:
            v1 = sum(1 for s in first_half if s.completed) / max(len(first_half), 1)
            v2 = sum(1 for s in second_half if s.completed) / max(len(second_half), 1)

        pct = ((v2 - v1) / max(v1, 0.01)) * 100
        direction = "up" if pct > 5 else "down" if pct < -5 else "stable"
        return {"metric": metric, "direction": direction, "change_pct": round(pct, 1)}

    # --- Goals ---

    def create_goal(
        self,
        user_id: str,
        goal_type: str,
        target: float,
        unit: str = "sessions",
        target_days: int = 30,
    ) -> Goal:
        """Create and store a practice goal owned by ``user_id``."""
        now = datetime.now(UTC)
        goal = Goal(
            goal_id=uuid.uuid4().hex[:12],
            user_id=user_id,
            goal_type=goal_type,
            target_value=target,
            unit=unit,
            start_date=now.isoformat(),
            target_date=(now + timedelta(days=target_days)).isoformat(),
        )
        self._goals.setdefault(user_id, []).append(goal)
        return goal

    def get_goals(self, user_id: str) -> list[dict[str, Any]]:
        """Return ``user_id``'s goals with recalculated progress and achievement flags."""
        goals = self._goals.get(user_id, [])
        for g in goals:
            g.current_value = self._goal_progress(g)
            g.achieved = g.current_value >= g.target_value
        return [asdict(g) for g in goals]

    def update_goal(self, user_id: str, goal_id: str, current: float) -> Goal | None:
        """Set ``current`` progress on ``user_id``'s goal, returning ``None`` if absent."""
        for g in self._goals.get(user_id, []):
            if g.goal_id == goal_id:
                g.current_value = current
                g.achieved = current >= g.target_value
                return g
        return None

    # --- Insights ---

    def get_insights(self, user_id: str, limit: int = 10) -> list[dict[str, Any]]:
        """Return up to ``limit`` active (undismissed) insights for ``user_id``."""
        active = [asdict(i) for i in self._insights.get(user_id, []) if not i.dismissed]
        return active[:limit]

    def dismiss_insight(self, user_id: str, insight_id: str) -> bool:
        """Mark ``user_id``'s insight as dismissed, returning ``False`` if absent."""
        for i in self._insights.get(user_id, []):
            if i.insight_id == insight_id:
                i.dismissed = True
                return True
        return False

    # --- Internal ---

    def _generate_insights(self, rec: SessionRecord) -> None:
        sessions = self._sessions.get(rec.user_id, [])
        insights = self._insights.setdefault(rec.user_id, [])

        count = len(sessions)
        if count in (5, 10, 25, 50, 100):
            insights.insert(
                0,
                Insight(
                    insight_id=uuid.uuid4().hex[:12],
                    user_id=rec.user_id,
                    insight_type="milestone",
                    title=f"{count} Sessions Milestone",
                    description=f"You've completed {count} sessions!",
                    priority="high",
                    action_items=["Keep your streak going"],
                    created_at=datetime.now(UTC).isoformat(),
                ),
            )

        if count >= 3 and all(not s.completed for s in sessions[-3:]):
            insights.insert(
                0,
                Insight(
                    insight_id=uuid.uuid4().hex[:12],
                    user_id=rec.user_id,
                    insight_type="warning",
                    title="Completion dropping",
                    description="Last 3 sessions incomplete. Try shorter protocols.",
                    priority="high",
                    action_items=["Try a 10-minute session", "Reduce distractions"],
                    created_at=datetime.now(UTC).isoformat(),
                ),
            )

    def _filter_by_range(self, user_id: str, time_range: str) -> list[SessionRecord]:
        sessions = self._sessions.get(user_id, [])
        if time_range == "all_time":
            return sessions
        now = datetime.now(UTC)
        deltas = {"today": 1, "week": 7, "month": 30, "quarter": 90, "year": 365}
        days = deltas.get(time_range, 30)
        cutoff = (now - timedelta(days=days)).isoformat()
        return [s for s in sessions if s.started_at >= cutoff]

    def _calc_streak(self, user_id: str) -> int:
        sessions = self._sessions.get(user_id, [])
        if not sessions:
            return 0
        if _HAS_RUST:
            timestamps = [datetime.fromisoformat(s.started_at).timestamp() for s in sessions]
            return int(_rust_streak(timestamps))
        dates = sorted({s.started_at[:10] for s in sessions}, reverse=True)
        streak = 1
        for i in range(1, len(dates)):
            d1 = datetime.fromisoformat(dates[i - 1])
            d2 = datetime.fromisoformat(dates[i])
            if (d1 - d2).days == 1:
                streak += 1
            else:
                break
        return streak

    def _top_protocols(self, sessions: list[SessionRecord]) -> list[str]:
        counts: dict[str, int] = {}
        for s in sessions:
            counts[s.protocol_type] = counts.get(s.protocol_type, 0) + 1
        return sorted(counts, key=lambda k: counts[k], reverse=True)[:3]

    def _goal_progress(self, goal: Goal) -> float:
        sessions = self._sessions.get(goal.user_id, [])
        if goal.unit == "sessions":
            return float(len([s for s in sessions if s.started_at >= goal.start_date]))
        if goal.unit == "minutes":
            return (
                sum(s.duration_seconds for s in sessions if s.started_at >= goal.start_date) / 60.0
            )
        return goal.current_value

    @staticmethod
    def ewma(data: list[float], alpha: float = 0.3) -> list[float]:
        """Exponentially weighted moving average. Rust path: py_ewma."""
        if _HAS_RUST:
            return list(_rust_ewma(data, alpha))
        if not data:
            return []
        result = [data[0]]
        for v in data[1:]:
            result.append(alpha * v + (1.0 - alpha) * result[-1])
        return result

    @staticmethod
    def sma(data: list[float], window: int = 7) -> list[float]:
        """Return simple moving average. Rust path: py_sma."""
        if _HAS_RUST:
            return list(_rust_sma(data, window))
        if len(data) < window or window == 0:
            return []
        result = []
        s = sum(data[:window])
        result.append(s / window)
        for i in range(window, len(data)):
            s += data[i] - data[i - window]
            result.append(s / window)
        return result

    @staticmethod
    def std_dev(data: list[float]) -> float:
        """Return standard deviation. Rust path: py_std_dev."""
        if _HAS_RUST:
            return float(_rust_std_dev(data))
        if len(data) < 2:
            return 0.0
        mean = sum(data) / len(data)
        variance = sum((v - mean) ** 2 for v in data) / len(data)
        return float(variance**0.5)

    @staticmethod
    def linear_predict(data: list[float], n_ahead: int = 7) -> list[float]:
        """Linear extrapolation forecast. Rust path: py_linear_predict."""
        if _HAS_RUST:
            return list(_rust_linear_predict(data, n_ahead))
        n = len(data)
        if n < 2:
            return [data[-1] if data else 0.0] * n_ahead
        x_mean = (n - 1) / 2.0
        y_mean = sum(data) / n
        num = sum((i - x_mean) * (v - y_mean) for i, v in enumerate(data))
        den = sum((i - x_mean) ** 2 for i in range(n))
        slope = num / den if abs(den) > 1e-15 else 0.0
        intercept = y_mean - slope * x_mean
        return [slope * (n + i) + intercept for i in range(n_ahead)]

    def _empty_metrics(self, user_id: str, time_range: str) -> dict[str, Any]:
        return {
            "user_id": user_id,
            "time_range": time_range,
            "total_sessions": 0,
            "completed_sessions": 0,
            "total_duration_min": 0,
            "avg_duration_min": 0,
            "completion_rate": 0,
            "streak_days": 0,
        }
