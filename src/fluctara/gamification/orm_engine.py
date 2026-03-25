# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""ORM-backed gamification engine — achievements, progress, challenges, leaderboards."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMGamificationEngine(PersistentEngineMixin):
    """Gamification engine with persistent storage.

    Stores user progress, achievements, challenge participation, and leaderboard data.
    """

    _engine_name = "gamification"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def get_progress(self, user_id: str) -> dict:
        existing = self._load("progress", user_id)
        if existing:
            return existing
        data = {
            "user_id": user_id,
            "xp": 0,
            "level": 1,
            "streak_days": 0,
            "achievements": [],
            "updated_at": datetime.now(UTC).isoformat(),
        }
        self._store("progress", user_id, data, user_id=user_id)
        return data

    def add_xp(self, user_id: str, amount: int, source: str = "") -> dict:
        progress = self.get_progress(user_id)
        progress["xp"] = progress.get("xp", 0) + amount
        progress["level"] = 1 + progress["xp"] // 1000
        progress["updated_at"] = datetime.now(UTC).isoformat()
        self._store("progress", user_id, progress, user_id=user_id)
        return progress

    def award_achievement(self, user_id: str, achievement_id: str, name: str) -> dict:
        aid = uuid.uuid4().hex[:16]
        data = {
            "id": aid,
            "user_id": user_id,
            "achievement_id": achievement_id,
            "name": name,
            "awarded_at": datetime.now(UTC).isoformat(),
        }
        self._store("achievement", aid, data, user_id=user_id)
        progress = self.get_progress(user_id)
        progress.setdefault("achievements", []).append(achievement_id)
        self._store("progress", user_id, progress, user_id=user_id)
        return data

    def get_achievements(self, user_id: str) -> list[dict]:
        return self._list_entities("achievement", user_id=user_id)

    def update_streak(self, user_id: str, days: int) -> dict:
        progress = self.get_progress(user_id)
        progress["streak_days"] = days
        progress["updated_at"] = datetime.now(UTC).isoformat()
        self._store("progress", user_id, progress, user_id=user_id)
        return progress
