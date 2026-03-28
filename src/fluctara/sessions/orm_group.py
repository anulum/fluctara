# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""ORM-backed group session manager — persists to SQLAlchemy GroupSession model."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.models import GroupSession as GroupORM


class ORMGroupSessionManager:
    def __init__(self, db: Session):
        self._db = db

    def create_room(
        self,
        host_user_id: str,
        protocol_id: str | None = None,
        max_participants: int = 10,
    ) -> dict[str, Any]:
        room = GroupORM(
            host_user_id=host_user_id,
            protocol_id=protocol_id,
            max_participants=max_participants,
        )
        self._db.add(room)
        self._db.commit()
        self._db.refresh(room)
        return {
            "room_id": room.id,
            "host_user_id": room.host_user_id,
            "protocol_id": room.protocol_id,
            "status": room.status,
        }

    def start_room(self, room_id: str, host_user_id: str) -> bool:
        room = self._db.get(GroupORM, room_id)
        if room is None or room.host_user_id != host_user_id:
            return False
        if room.status != "waiting":
            return False
        room.status = "active"
        room.started_at = datetime.now(UTC)
        self._db.commit()
        return True

    def end_room(self, room_id: str) -> dict[str, Any] | None:
        room = self._db.get(GroupORM, room_id)
        if room is None:
            return None
        room.status = "ended"
        room.ended_at = datetime.now(UTC)
        self._db.commit()
        return {"room_id": room.id, "status": room.status}

    def get_room(self, room_id: str) -> dict[str, Any] | None:
        room = self._db.get(GroupORM, room_id)
        if room is None:
            return None
        return {
            "room_id": room.id,
            "host_user_id": room.host_user_id,
            "protocol_id": room.protocol_id,
            "status": room.status,
            "max_participants": room.max_participants,
            "created_at": room.created_at.isoformat() if room.created_at else None,
        }

    def list_active(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = (
            self._db.query(GroupORM)
            .filter(GroupORM.status.in_(["waiting", "active"]))
            .order_by(GroupORM.created_at.desc())
            .limit(limit)
            .all()
        )
        return [{"room_id": r.id, "status": r.status, "protocol_id": r.protocol_id} for r in rows]
