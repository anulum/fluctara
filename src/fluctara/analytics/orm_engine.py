# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""ORM-backed analytics engine — persists sessions, goals, insights via GenericStore."""

from __future__ import annotations

import uuid
from dataclasses import asdict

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

    def record_session(self, rec: SessionRecord) -> dict:
        data = asdict(rec)
        self._store("session", rec.session_id, data, user_id=rec.user_id)
        return {"recorded": True, "session_id": rec.session_id}

    def get_sessions(self, user_id: str, limit: int = 50) -> list[dict]:
        return self._list_entities("session", user_id=user_id, limit=limit)

    def create_goal(
        self,
        user_id: str,
        goal_type: str,
        target_value: float,
        unit: str = "sessions",
    ) -> dict:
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

    def get_goals(self, user_id: str) -> list[dict]:
        return self._list_entities("goal", user_id=user_id)

    def delete_goal(self, goal_id: str) -> bool:
        return self._delete("goal", goal_id)

    def session_count(self, user_id: str) -> int:
        return self._count_entities("session", user_id=user_id)
