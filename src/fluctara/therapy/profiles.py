# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Therapy profiles and their mood histories
"""Therapy profiles and their mood histories."""

from __future__ import annotations

import statistics
import uuid
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin
from fluctara.therapy.models import (
    UserTherapyProfile,
)


class TherapyProfiles(PersistentEngineMixin):
    """Keep preferences, session counts and mood entries in the same sealed profile."""

    _engine_name = "therapy"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Bind to ``db``, or keep state in memory when no session is given."""
        self._init_persistent(db)

    def _default_profile(self, user_id: str) -> dict[str, Any]:
        return asdict(UserTherapyProfile(user_id=user_id))

    def get_profile(self, user_id: str) -> dict[str, Any]:
        """Return the caller's profile, creating the empty one on first read."""
        return self._store_if_absent(
            "profile", user_id, self._default_profile(user_id), user_id=user_id
        )

    def update_profile(self, user_id: str, updates: dict[str, Any]) -> dict[str, Any]:
        """Replace the profile fields named in ``updates`` and return the profile."""

        def _apply(data: dict[str, Any]) -> dict[str, Any]:
            for k, v in updates.items():
                if k in data:
                    data[k] = v
            return data

        updated = self._mutate(
            "profile",
            user_id,
            _apply,
            user_id=user_id,
            create_default=lambda: self._default_profile(user_id),
        )
        assert updated is not None  # create_default guarantees a persisted state
        return updated

    def log_mood(
        self,
        user_id: str,
        score: int,
        energy: int,
        anxiety: int,
        sleep_hours: float,
        *,
        before_write: Callable[[], None] | None = None,
    ) -> dict[str, Any]:
        """Record and return one entry with scores clamped to 1-10.

        Run the HTTP caller's consent check before each persistence attempt.
        """
        entry: dict[str, Any] = {
            "id": uuid.uuid4().hex[:12],
            "score": max(1, min(10, score)),
            "energy": max(1, min(10, energy)),
            "anxiety": max(1, min(10, anxiety)),
            "sleep_hours": sleep_hours,
            "timestamp": datetime.now(UTC).isoformat(),
        }

        def _append(data: dict[str, Any]) -> dict[str, Any]:
            """Check permission again after any optimistic write conflict."""
            if before_write is not None:
                before_write()
            data["mood_entries"].append(entry)
            return data

        self._mutate(
            "profile",
            user_id,
            _append,
            user_id=user_id,
            create_default=lambda: self._default_profile(user_id),
        )
        return entry

    def get_mood_entries(self, user_id: str, limit: int = 30) -> list[dict[str, Any]]:
        """Return the caller's latest ``limit`` mood entries, oldest first."""
        profile = self._load("profile", user_id)
        if profile is None:
            return []
        entries: list[dict[str, Any]] = profile["mood_entries"][-limit:]
        return entries

    def get_mood_summary(self, user_id: str, days: int = 7) -> dict[str, Any]:
        """Return averages of the caller's mood entries of the last ``days`` days."""
        profile = self._load("profile", user_id)
        if profile is None:
            return {"user_id": user_id, "period_days": days, "entries": 0}
        cutoff = (datetime.now(UTC) - timedelta(days=days)).isoformat()
        recent = [e for e in profile["mood_entries"] if e["timestamp"] >= cutoff]
        if not recent:
            return {"user_id": user_id, "period_days": days, "entries": 0}
        return {
            "user_id": user_id,
            "period_days": days,
            "entries": len(recent),
            "avg_score": round(statistics.mean(e["score"] for e in recent), 2),
            "avg_energy": round(statistics.mean(e["energy"] for e in recent), 2),
            "avg_anxiety": round(statistics.mean(e["anxiety"] for e in recent), 2),
            "avg_sleep_hours": round(statistics.mean(e["sleep_hours"] for e in recent), 2),
        }
