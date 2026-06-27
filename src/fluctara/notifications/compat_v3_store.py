# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — V3 notification compat store
"""Durable storage adapter for the v3 notification compatibility API."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.models import Notification
from fluctara.notifications.orm_engine import ORMNotificationEngine


class V3NotificationCompatStore:
    """Persist and mutate v3 compatibility notifications through the ORM model."""

    def __init__(self, db: Session) -> None:
        """Create a store bound to a request-scoped SQLAlchemy session."""
        self._db = db
        self._engine = ORMNotificationEngine(db)

    def create(
        self,
        *,
        user_id: str,
        title: str,
        body: str,
        channel: str,
        priority: str,
        template_id: str | None,
        metadata: dict[str, Any],
    ) -> dict[str, Any]:
        """Persist one v3 compatibility notification."""
        created = self._engine.send(
            user_id,
            title,
            body,
            channel,
            template_id=template_id or "",
            channels=[channel],
            priority=priority,
            category="compat_v3",
            metadata=metadata,
        )
        return _to_v3(created)

    def list_for_user(
        self,
        user_id: str,
        *,
        status: str | None = None,
        limit: int = 50,
        include_dismissed: bool = True,
    ) -> list[dict[str, Any]]:
        """List one user's durable v3 notifications newest first."""
        rows = self._engine.list_for_user(user_id, limit=limit, status=status)
        if not include_dismissed:
            rows = [row for row in rows if row["status"] != "dismissed"]
        return [_to_v3(row) for row in rows]

    def unread_count(self, user_id: str) -> int:
        """Return the delivered unread count for one v3 compatibility inbox."""
        return self._engine.unread_count(user_id)

    def mark_read(self, notification_id: str, *, user_id: str) -> bool:
        """Mark an owned notification read unless it was dismissed."""
        row = self._get_owned(notification_id, user_id)
        if row is None or row.status == "dismissed":
            return False
        return self._engine.mark_read(notification_id, user_id=user_id)

    def mark_all_read(self, user_id: str) -> int:
        """Mark all delivered notifications read for one v3 compatibility inbox."""
        return self._engine.mark_all_read(user_id)

    def dismiss(self, notification_id: str, *, user_id: str) -> bool:
        """Dismiss an owned notification."""
        return self._engine.dismiss(notification_id, user_id=user_id)

    def stats(self, user_id: str) -> dict[str, Any]:
        """Return v3 status and channel counts for one user."""
        rows = self._all_for_user(user_id)
        by_status: dict[str, int] = {}
        by_channel: dict[str, int] = {}
        for row in rows:
            status = row.status or ("read" if row.is_read else "delivered")
            by_status[status] = by_status.get(status, 0) + 1
            by_channel[row.channel] = by_channel.get(row.channel, 0) + 1
        return {
            "user_id": user_id,
            "total": len(rows),
            "by_status": by_status,
            "by_channel": by_channel,
        }

    def total_count(self) -> int:
        """Return total stored notification rows for status reporting."""
        return int(self._db.query(Notification).count())

    def _get_owned(self, notification_id: str, user_id: str) -> Notification | None:
        row = self._db.get(Notification, notification_id)
        if row is None or row.user_id != user_id:
            return None
        return row

    def _all_for_user(self, user_id: str) -> list[Notification]:
        return (
            self._db.query(Notification)
            .filter(Notification.user_id == user_id)
            .order_by(Notification.created_at.desc())
            .all()
        )


def _to_v3(row: dict[str, Any]) -> dict[str, Any]:
    metadata = row["metadata"]
    return {
        "id": str(row["id"]),
        "user_id": str(row["user_id"]),
        "title": str(row["title"]),
        "body": str(row["body"]),
        "channel": str(row["channel"]),
        "priority": str(row["priority"]),
        "template_id": str(row["template_id"]) or None,
        "metadata": dict(metadata) if isinstance(metadata, dict) else {},
        "status": str(row["status"]),
        "created_at": str(row["created_at"]),
        "read_at": row["read_at"],
    }
