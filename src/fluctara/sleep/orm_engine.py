# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""ORM-backed sleep engine — persists sleep sessions, circadian profiles via GenericStore."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMSleepEngine(PersistentEngineMixin):
    """Sleep engine with persistent storage.

    Stores sleep sessions, dream sessions, and circadian profiles.
    """

    _engine_name = "sleep"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def start_sleep_session(self, target_stage: str = "n3") -> dict:
        sid = uuid.uuid4().hex[:16]
        data = {
            "session_id": sid,
            "started_at": datetime.now(UTC).isoformat(),
            "target_stage": target_stage,
            "current_stage": "awake",
            "stages_history": [],
            "total_deep_min": 0.0,
            "total_rem_min": 0.0,
            "sleep_score": 0.0,
        }
        self._store("sleep_session", sid, data)
        return data

    def update_stage(self, session_id: str, stage: str, duration_min: float = 0.0) -> dict | None:
        s = self._load("sleep_session", session_id)
        if not s:
            return None
        s["current_stage"] = stage
        s["stages_history"].append(
            {"stage": stage, "duration_min": duration_min, "at": datetime.now(UTC).isoformat()}
        )
        if stage == "n3":
            s["total_deep_min"] = s.get("total_deep_min", 0.0) + duration_min
        elif stage == "rem":
            s["total_rem_min"] = s.get("total_rem_min", 0.0) + duration_min
        self._store("sleep_session", session_id, s)
        return s

    def end_sleep_session(self, session_id: str) -> dict | None:
        s = self._load("sleep_session", session_id)
        if not s:
            return None
        s["ended_at"] = datetime.now(UTC).isoformat()
        deep = s.get("total_deep_min", 0.0)
        rem = s.get("total_rem_min", 0.0)
        total = deep + rem
        s["sleep_score"] = round(min(100.0, (deep * 1.5 + rem) / max(total, 1) * 100), 1)
        self._store("sleep_session", session_id, s)
        return s

    def set_circadian_profile(
        self, user_id: str, chronotype: str = "intermediate", **kwargs
    ) -> dict:
        data = {
            "user_id": user_id,
            "chronotype": chronotype,
            "wake_time": kwargs.get("wake_time", "07:00"),
            "sleep_time": kwargs.get("sleep_time", "23:00"),
        }
        self._store("circadian_profile", user_id, data, user_id=user_id)
        return data

    def get_circadian_profile(self, user_id: str) -> dict | None:
        return self._load("circadian_profile", user_id)
