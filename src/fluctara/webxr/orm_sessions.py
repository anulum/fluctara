# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM XR Session Store
"""ORM-backed XR session store — rooms and sessions."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMXRSessionStore(PersistentEngineMixin):
    """Persistent XR session store: rooms and sessions."""

    _engine_name = "webxr"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def create_room(self, name: str, owner_id: str, max_users: int = 10) -> dict[str, Any]:
        rid = uuid.uuid4().hex[:16]
        data = {
            "room_id": rid,
            "name": name,
            "owner_id": owner_id,
            "max_users": max_users,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("room", rid, data, user_id=owner_id)
        return data

    def get_room(self, room_id: str) -> dict[str, Any] | None:
        return self._load("room", room_id)

    def list_rooms(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("room", limit=limit)

    def delete_room(self, room_id: str) -> bool:
        return self._delete("room", room_id)

    def start_session(self, room_id: str, user_id: str) -> dict[str, Any]:
        sid = uuid.uuid4().hex[:16]
        data = {
            "session_id": sid,
            "room_id": room_id,
            "user_id": user_id,
            "status": "active",
            "started_at": datetime.now(UTC).isoformat(),
        }
        self._store("session", sid, data, user_id=user_id)
        return data

    def end_session(self, session_id: str) -> dict[str, Any] | None:
        s = self._load("session", session_id)
        if not s:
            return None
        s["status"] = "ended"
        s["ended_at"] = datetime.now(UTC).isoformat()
        self._store("session", session_id, s)
        return s
