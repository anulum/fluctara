# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""ORM-backed analytics engine — full replacement with persistent storage."""

from __future__ import annotations

import uuid
from dataclasses import asdict
from typing import Any

from sqlalchemy.orm import Session

from fluctara.analytics.engine import Goal, SessionRecord
from fluctara.db.persistent import PersistentEngineMixin


class ORMAnalyticsEngine(PersistentEngineMixin):
    """Analytics engine with persistent storage.

    Stores session records, goals, and insights in GenericStore.
    Falls back to in-memory when no DB session is provided.
    """

    _engine_name = "analytics"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def record_session(self, rec: SessionRecord) -> dict[str, Any]:
        data = asdict(rec)
        self._store("session", rec.session_id, data, user_id=rec.user_id)
        return {"recorded": True, "session_id": rec.session_id}

    def get_sessions(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("session", user_id=user_id, limit=limit)

    def create_goal(
        self,
        user_id: str,
        goal_type: str,
        target_value: float,
        unit: str = "sessions",
    ) -> dict[str, Any]:
        gid = uuid.uuid4().hex[:16]
        goal = Goal(
            goal_id=gid,
            user_id=user_id,
            goal_type=goal_type,
            target_value=target_value,
            unit=unit,
        )
        data = asdict(goal)
        self._store("goal", gid, data, user_id=user_id)
        return data

    def get_goals(self, user_id: str) -> list[dict[str, Any]]:
        return self._list_entities("goal", user_id=user_id)

    def delete_goal(self, goal_id: str) -> bool:
        return self._delete("goal", goal_id)

    def session_count(self, user_id: str) -> int:
        return self._count_entities("session", user_id=user_id)

    def get_history(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("session", user_id=user_id, limit=limit)

    def get_metrics(self, user_id: str, time_range: str = "month") -> dict[str, Any]:
        sessions = self._list_entities("session", user_id=user_id)
        if not sessions:
            return {
                "user_id": user_id,
                "time_range": time_range,
                "total_sessions": 0,
                "completed_sessions": 0,
                "total_duration_min": 0,
                "avg_duration_min": 0,
                "completion_rate": 0,
            }
        total = len(sessions)
        completed = [s for s in sessions if s.get("completed")]
        durations = [s.get("duration_seconds", 0) for s in sessions]
        return {
            "user_id": user_id,
            "time_range": time_range,
            "total_sessions": total,
            "completed_sessions": len(completed),
            "total_duration_min": round(sum(durations) / 60, 1),
            "avg_duration_min": round(sum(durations) / len(durations) / 60, 1),
            "completion_rate": round(len(completed) / total, 2),
        }

    def get_trends(self, user_id: str, metric: str = "duration") -> dict[str, Any]:
        sessions = self._list_entities("session", user_id=user_id)
        values = [s.get("duration_seconds", 0) for s in sessions]
        if len(values) < 2:
            return {"metric": metric, "direction": "stable", "data_points": len(values)}
        avg_first = sum(values[: len(values) // 2]) / max(1, len(values) // 2)
        avg_second = sum(values[len(values) // 2 :]) / max(1, len(values) - len(values) // 2)
        if avg_second > avg_first:
            direction = "improving"
        elif avg_second < avg_first:
            direction = "declining"
        else:
            direction = "stable"
        return {"metric": metric, "direction": direction, "data_points": len(values)}

    def update_goal(
        self, user_id: str, goal_id: str, current_value: float
    ) -> dict[str, Any] | None:
        goal = self._load("goal", goal_id)
        if not goal:
            return None
        goal["current_value"] = current_value
        goal["achieved"] = current_value >= goal.get("target_value", 0)
        self._store("goal", goal_id, goal, user_id=user_id)
        return goal

    def get_insights(self, user_id: str, limit: int = 10) -> list[dict[str, Any]]:
        return self._list_entities("insight", user_id=user_id, limit=limit)

    def dismiss_insight(self, user_id: str, insight_id: str) -> bool:
        return self._delete("insight", insight_id)
