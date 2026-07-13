# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Therapy Session Store
"""ORM-backed therapy session store — sessions and mood logs."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMTherapySessionStore(PersistentEngineMixin):
    """Persistent therapy session store: sessions and mood logs."""

    _engine_name = "therapy"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def create_session(
        self, user_id: str, protocol_id: str = "", duration_min: float = 30.0
    ) -> dict[str, Any]:
        sid = uuid.uuid4().hex[:16]
        data = {
            "session_id": sid,
            "user_id": user_id,
            "protocol_id": protocol_id,
            "duration_min": duration_min,
            "status": "scheduled",
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("session", sid, data, user_id=user_id)
        return data

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        return self._load("session", session_id)

    def complete_session(self, session_id: str) -> dict[str, Any] | None:
        s = self._load("session", session_id)
        if not s:
            return None
        s["status"] = "completed"
        s["completed_at"] = datetime.now(UTC).isoformat()
        self._store("session", session_id, s)
        return s

    def list_sessions(self, user_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("session", user_id=user_id, limit=limit)

    def log_mood(self, user_id: str, score: float, notes: str = "") -> dict[str, Any]:
        mid = uuid.uuid4().hex[:16]
        data = {
            "mood_id": mid,
            "user_id": user_id,
            "score": score,
            "notes": notes,
            "logged_at": datetime.now(UTC).isoformat(),
        }
        self._store("mood_log", mid, data, user_id=user_id)
        return data

    def list_mood_logs(self, user_id: str, limit: int = 100) -> list[dict[str, Any]]:
        return self._list_entities("mood_log", user_id=user_id, limit=limit)
