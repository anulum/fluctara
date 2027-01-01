# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Notification Store
"""ORM-backed notification store — persists to SQLAlchemy Notification model."""

from __future__ import annotations

import json
import math
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import case, func, inspect, text
from sqlalchemy.orm import Session

from fluctara.db.models import Notification as NotifORM
from fluctara.notifications.metadata_keys import nested_keys

# Older inboxes acquired the default "delivered" status even on read rows.
# Preserve an explicit dismissal regardless of the earlier read flag.
_DELIVERY = NotifORM.status.in_(("", "delivered"))
_UNREAD = _DELIVERY & NotifORM.is_read.is_not(True)
_inbox_status = case(
    (_UNREAD, "delivered"),
    (_DELIVERY, "read"),
    else_=NotifORM.status,
)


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
            requested = "delivered" if status == "unread" else status
            query = query.filter(_inbox_status == requested)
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
                _UNREAD,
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
        changed = (
            self._db.query(NotifORM)
            .filter(NotifORM.user_id == user_id, _UNREAD)
            .update({"is_read": True, "status": "read", "read_at": datetime.now(UTC)})
        )
        self._db.commit()
        return changed

    def user_stats(self, user_id: str) -> dict[str, int]:
        """Count the caller's stored statuses without loading individual deliveries."""
        counts = {
            status: count
            for status, count in self._db.query(_inbox_status, func.count())
            .filter(NotifORM.user_id == user_id)
            .group_by(_inbox_status)
        }
        return {
            "total": sum(counts.values()),
            "unread": counts.get("delivered", 0),
            "read": counts.get("read", 0),
            "dismissed": counts.get("dismissed", 0),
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
        """Find a notification by ID, requiring an owner match when supplied."""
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
    """Serialize notification context and channel lists deterministically."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _stored_number(text: str) -> float | None:
    """Read an old non-finite number as null and preserve the rest of its metadata."""
    number = float(text)
    return number if math.isfinite(number) else None


def _json_load(value: str | None, fallback: Any) -> Any:
    """Recover missing or malformed legacy fields using their schema defaults."""
    if not value:
        return fallback
    try:
        return json.loads(value, parse_float=_stored_number, parse_constant=_stored_number)
    except json.JSONDecodeError:
        return fallback


def _iso(value: datetime | None) -> str | None:
    """Format an optional lifecycle timestamp."""
    return value.isoformat() if value else None


def _row_to_dict(row: NotifORM) -> dict[str, Any]:
    """Expose the inbox record with the same status used by aggregate queries."""
    status = row.status or "delivered"
    if status == "delivered" and row.is_read:
        status = "read"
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
