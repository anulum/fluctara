# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Notification Store
"""ORM-backed notification store — persists to SQLAlchemy Notification model."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

from fluctara.db.models import Notification as NotifORM
from fluctara.notifications.metadata_keys import nested_keys


class ORMNotificationStore:
    """Database-backed lifecycle engine for non-email user notifications."""

    def __init__(self, db: Session):
        """Create the engine and apply additive compatibility columns if needed."""
        self._db = db
        self._ensure_schema_compatibility()

    def send(
        self,
        user_id: str,
        title: str,
        body: str | None = None,
        channel: str = "in_app",
        *,
        template_id: str = "",
        channels: list[str] | None = None,
        priority: str = "normal",
        category: str = "system",
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Persist one delivered notification and return the public API shape."""
        channel_list = channels if channels is not None else [channel]
        primary_channel = channel_list[0] if channel_list else channel
        notif = NotifORM(
            user_id=user_id,
            title=title,
            body=body,
            channel=primary_channel,
            template_id=template_id,
            channels_json=_json_dump(channel_list),
            priority=priority,
            status="delivered",
            category=category,
            metadata_json=_json_dump(metadata or {}),
            is_read=False,
        )
        self._db.add(notif)
        self._db.commit()
        self._db.refresh(notif)
        return _row_to_dict(notif)

    def list_for_user(
        self, user_id: str, limit: int = 50, status: str | None = None
    ) -> list[dict[str, Any]]:
        """List notifications for one user, newest first, optionally by status."""
        query = self._db.query(NotifORM).filter(NotifORM.user_id == user_id)
        if status:
            query = query.filter(NotifORM.status == status)
        rows = query.order_by(NotifORM.created_at.desc()).limit(limit).all()
        return [_row_to_dict(row) for row in rows]

    def mark_read(self, notif_id: str, *, user_id: str | None = None) -> bool:
        """Mark one notification read, scoped to ``user_id`` when provided."""
        row = self._get_owned(notif_id, user_id)
        if row is None:
            return False
        row.is_read = True
        row.status = "read"
        row.read_at = datetime.now(UTC)
        self._db.commit()
        return True

    def unread_count(self, user_id: str) -> int:
        """Return delivered unread notification count for one user."""
        return int(
            self._db.query(NotifORM)
            .filter(
                NotifORM.user_id == user_id,
                NotifORM.is_read.is_(False),
                NotifORM.status == "delivered",
            )
            .count()
        )

    def dismiss(self, notif_id: str, *, user_id: str | None = None) -> bool:
        """Dismiss one notification, scoped to ``user_id`` when provided."""
        row = self._get_owned(notif_id, user_id)
        if row is None:
            return False
        row.status = "dismissed"
        row.dismissed_at = datetime.now(UTC)
        self._db.commit()
        return True

    def mark_all_read(self, user_id: str) -> int:
        """Mark every delivered notification for one user read."""
        now = datetime.now(UTC)
        rows = (
            self._db.query(NotifORM)
            .filter(NotifORM.user_id == user_id, NotifORM.status == "delivered")
            .all()
        )
        for row in rows:
            row.is_read = True
            row.status = "read"
            row.read_at = now
        self._db.commit()
        return len(rows)

    def user_stats(self, user_id: str) -> dict[str, int]:
        """Return aggregate lifecycle counts for one user's notifications."""
        rows = self._db.query(NotifORM.status).filter(NotifORM.user_id == user_id).all()
        statuses = [str(status) for (status,) in rows]
        return {
            "total": len(statuses),
            "unread": sum(1 for status in statuses if status == "delivered"),
            "read": sum(1 for status in statuses if status == "read"),
            "dismissed": sum(1 for status in statuses if status == "dismissed"),
        }

    def delete(self, notif_id: str, *, user_id: str | None = None) -> bool:
        """Delete one notification, scoped to ``user_id`` when provided."""
        row = self._get_owned(notif_id, user_id)
        if row is None:
            return False
        self._db.delete(row)
        self._db.commit()
        return True

    def _get_owned(self, notif_id: str, user_id: str | None) -> NotifORM | None:
        row = self._db.get(NotifORM, notif_id)
        if row is None:
            return None
        if user_id is not None and row.user_id != user_id:
            return None
        return row

    def _ensure_schema_compatibility(self) -> None:
        """Apply additive notification columns for legacy SQLite deployments."""
        bind = self._db.get_bind()
        if not inspect(bind).has_table("notifications"):
            return
        existing = {column["name"] for column in inspect(bind).get_columns("notifications")}
        statements = _ADDITIVE_NOTIFICATION_COLUMNS
        changed = False
        for column, statement in statements.items():
            if column not in existing:
                self._db.execute(text(statement))
                changed = True
        if changed:
            self._db.commit()

    def delete_with_metadata_keys(self, user_id: str, matches: Callable[[str], bool]) -> int:
        """Delete ``user_id``'s notifications whose metadata has a key ``matches`` accepts.

        Keys of nested objects and lists count (:func:`nested_keys`); stored metadata that is not
        an object or a list has no keys. A fired alert keeps the metric values it was evaluated
        with in its metadata and renders them into its text, so the whole notification goes.
        Returns how many were deleted.
        """
        rows = self._db.query(NotifORM).filter(NotifORM.user_id == user_id).all()
        doomed = [
            row
            for row in rows
            if any(matches(key) for key in nested_keys(_json_load(row.metadata_json, {})))
        ]
        for row in doomed:
            self._db.delete(row)
        if doomed:
            self._db.commit()
        return len(doomed)


def _json_dump(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def _json_load(value: str | None, fallback: Any) -> Any:
    if not value:
        return fallback
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return fallback


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _row_to_dict(row: NotifORM) -> dict[str, Any]:
    status = row.status or ("read" if row.is_read else "delivered")
    channels = _json_load(row.channels_json, [row.channel or "in_app"])
    metadata = _json_load(row.metadata_json, {})
    created_at = row.created_at or datetime.now(UTC)
    return {
        "id": row.id,
        "notification_id": row.id,
        "user_id": row.user_id,
        "template_id": row.template_id or "",
        "title": row.title,
        "body": row.body or "",
        "channel": row.channel,
        "channels": channels,
        "priority": row.priority or "normal",
        "status": status,
        "category": row.category or "system",
        "metadata": metadata,
        "is_read": row.is_read,
        "created_at": created_at.isoformat(),
        "read_at": _iso(row.read_at),
        "dismissed_at": _iso(row.dismissed_at),
    }


_ADDITIVE_NOTIFICATION_COLUMNS = {
    "template_id": (
        "ALTER TABLE notifications ADD COLUMN template_id VARCHAR(128) NOT NULL DEFAULT ''"
    ),
    "channels_json": (
        "ALTER TABLE notifications ADD COLUMN "
        """channels_json TEXT NOT NULL DEFAULT '["in_app"]'"""
    ),
    "priority": (
        "ALTER TABLE notifications ADD COLUMN priority VARCHAR(32) NOT NULL DEFAULT 'normal'"
    ),
    "status": (
        "ALTER TABLE notifications ADD COLUMN status VARCHAR(32) NOT NULL DEFAULT 'delivered'"
    ),
    "category": (
        "ALTER TABLE notifications ADD COLUMN category VARCHAR(64) NOT NULL DEFAULT 'system'"
    ),
    "metadata_json": (
        "ALTER TABLE notifications ADD COLUMN metadata_json TEXT NOT NULL DEFAULT '{}'"
    ),
    "dismissed_at": "ALTER TABLE notifications ADD COLUMN dismissed_at DATETIME",
}
