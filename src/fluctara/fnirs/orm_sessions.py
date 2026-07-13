# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM FNIRS Session Store
"""ORM-backed fNIRS session store — sessions and readings."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMFNIRSSessionStore(PersistentEngineMixin):
    """Persistent fNIRS session store: sessions and readings."""

    _engine_name = "fnirs"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def start_session(self, user_id: str, device_id: str = "", channels: int = 8) -> dict[str, Any]:
        sid = uuid.uuid4().hex[:16]
        data = {
            "session_id": sid,
            "user_id": user_id,
            "device_id": device_id,
            "channels": channels,
            "status": "active",
            "started_at": datetime.now(UTC).isoformat(),
        }
        self._store("session", sid, data, user_id=user_id)
        return data

    def end_session(self, session_id: str) -> dict[str, Any] | None:
        s = self._load("session", session_id)
        if not s:
            return None
        s["status"] = "completed"
        s["ended_at"] = datetime.now(UTC).isoformat()
        self._store("session", session_id, s)
        return s

    def list_sessions(self, user_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("session", user_id=user_id, limit=limit)

    def store_reading(
        self, session_id: str, channel: int, hbo: float, hbr: float
    ) -> dict[str, Any]:
        rid = uuid.uuid4().hex[:16]
        data = {
            "reading_id": rid,
            "session_id": session_id,
            "channel": channel,
            "hbo": hbo,
            "hbr": hbr,
            "recorded_at": datetime.now(UTC).isoformat(),
        }
        self._store("reading", rid, data)
        return data

    def list_readings(self, limit: int = 200) -> list[dict[str, Any]]:
        return self._list_entities("reading", limit=limit)
