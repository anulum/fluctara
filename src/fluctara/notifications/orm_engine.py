# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""ORM-backed notification engine — persists to SQLAlchemy Notification model."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.models import Notification as NotifORM


class ORMNotificationEngine:
    def __init__(self, db: Session):
        self._db = db

    def send(
        self, user_id: str, title: str, body: str | None = None, channel: str = "in_app"
    ) -> dict[str, Any]:
        notif = NotifORM(user_id=user_id, title=title, body=body, channel=channel)
        self._db.add(notif)
        self._db.commit()
        self._db.refresh(notif)
        return {"id": notif.id, "title": notif.title, "channel": notif.channel}

    def list_for_user(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        rows = (
            self._db.query(NotifORM)
            .filter(NotifORM.user_id == user_id)
            .order_by(NotifORM.created_at.desc())
            .limit(limit)
            .all()
        )
        return [
            {
                "id": r.id,
                "title": r.title,
                "body": r.body,
                "channel": r.channel,
                "is_read": r.is_read,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]

    def mark_read(self, notif_id: str) -> bool:
        row = self._db.get(NotifORM, notif_id)
        if row is None:
            return False
        row.is_read = True
        row.read_at = datetime.now(UTC)
        self._db.commit()
        return True

    def unread_count(self, user_id: str) -> int:
        return int(
            self._db.query(NotifORM)
            .filter(NotifORM.user_id == user_id, NotifORM.is_read == False)  # noqa: E712
            .count()
        )

    def delete(self, notif_id: str) -> bool:
        row = self._db.get(NotifORM, notif_id)
        if row is None:
            return False
        self._db.delete(row)
        self._db.commit()
        return True
