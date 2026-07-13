# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Timeline Store
"""ORM-backed timeline store — persists timelines and their events."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMTimelineStore(PersistentEngineMixin):
    _engine_name = "temporal"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def create_timeline(self, user_id: str, name: str, description: str = "") -> dict[str, Any]:
        tid = uuid.uuid4().hex[:16]
        data = {
            "timeline_id": tid,
            "user_id": user_id,
            "name": name,
            "description": description,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("timeline", tid, data, user_id=user_id)
        return data

    def get_timeline(self, timeline_id: str) -> dict[str, Any] | None:
        return self._load("timeline", timeline_id)

    def list_timelines(self, user_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("timeline", user_id=user_id, limit=limit)

    def add_event(
        self, timeline_id: str, label: str, timestamp: str = "", data: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        eid = uuid.uuid4().hex[:16]
        event = {
            "event_id": eid,
            "timeline_id": timeline_id,
            "label": label,
            "timestamp": timestamp or datetime.now(UTC).isoformat(),
            "data": data or {},
        }
        self._store("event", eid, event)
        return event

    def get_event(self, event_id: str) -> dict[str, Any] | None:
        return self._load("event", event_id)

    def delete_event(self, event_id: str) -> bool:
        return self._delete("event", event_id)
