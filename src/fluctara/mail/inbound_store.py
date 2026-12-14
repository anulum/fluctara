# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Inbound Mail Store
"""SQLite persistence for inbound mail metadata and intake audit events."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from fluctara.platform.sqlite_paths import close_with_owner

INBOUND_SCHEMA_VERSION = 1

INBOUND_SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS schema_version (
    component TEXT PRIMARY KEY,
    version INTEGER NOT NULL,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mail_inbound_events (
    id TEXT PRIMARY KEY,
    mailbox_role TEXT NOT NULL,
    provider_message_id TEXT,
    classification TEXT NOT NULL,
    sender_domain TEXT,
    recipient_hash TEXT,
    subject_hash TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    suppression_scope TEXT,
    suppression_reason TEXT,
    has_attachments INTEGER NOT NULL DEFAULT 0,
    attachment_count INTEGER NOT NULL DEFAULT 0,
    action_required INTEGER NOT NULL DEFAULT 1,
    auto_executed INTEGER NOT NULL DEFAULT 0,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    UNIQUE(mailbox_role, provider_message_id)
);

CREATE INDEX IF NOT EXISTS idx_mail_inbound_events_class_created
    ON mail_inbound_events(classification, created_at);
"""

UPSERT_INBOUND_SCHEMA_VERSION_SQL = """
INSERT INTO schema_version (component, version, applied_at)
VALUES ('mail_inbound', ?, ?)
ON CONFLICT(component) DO UPDATE SET
    version = excluded.version,
    applied_at = excluded.applied_at
"""


class SQLiteInboundMailStore:
    """Persist inbound mail audit metadata in the configured mail database."""

    def __init__(self, path: str) -> None:
        """Open (or create) the inbound event table in the SQLite database at ``path``."""
        self._path = path
        self._lock = threading.RLock()
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        close_with_owner(self, self._conn)
        self._conn.row_factory = sqlite3.Row
        self._ensure_schema()

    @property
    def path(self) -> str:
        """Return the SQLite database path backing this inbound store."""
        return self._path

    def close(self) -> None:
        """Close the SQLite connection."""
        with self._lock:
            self._conn.close()

    def record_event(self, event: Mapping[str, object]) -> dict[str, Any]:
        """Persist an inbound event idempotently by provider message ID.

        The persisted row intentionally stores hashes and bounded metadata, not
        raw message bodies or raw subjects.
        """
        if bool(event.get("auto_executed", False)):
            raise ValueError("inbound mail events cannot auto-execute account actions")
        event_id = f"inbound-{uuid.uuid4().hex}"
        provider_message_id = _optional_str(event.get("provider_message_id"))
        now = _now()
        with self._lock:
            self._conn.execute(
                """
                INSERT OR IGNORE INTO mail_inbound_events (
                    id, mailbox_role, provider_message_id, classification,
                    sender_domain, recipient_hash, subject_hash, payload_hash,
                    suppression_scope, suppression_reason, has_attachments,
                    attachment_count, action_required, auto_executed,
                    metadata_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (
                    event_id,
                    str(event["mailbox_role"]),
                    provider_message_id,
                    str(event["classification"]),
                    _optional_str(event.get("sender_domain")),
                    _optional_str(event.get("recipient_hash")),
                    str(event["subject_hash"]),
                    str(event["payload_hash"]),
                    _optional_str(event.get("suppression_scope")),
                    _optional_str(event.get("suppression_reason")),
                    _bool_int(event.get("has_attachments", False)),
                    _int_value(event.get("attachment_count", 0)),
                    _bool_int(event.get("action_required", True)),
                    json.dumps(
                        dict(cast(Mapping[str, object], event.get("metadata", {}))),
                        sort_keys=True,
                    ),
                    now,
                ),
            )
            self._conn.commit()
        if provider_message_id is not None:
            return cast(
                dict[str, Any],
                self._fetch_by_provider_message_id(
                    mailbox_role=str(event["mailbox_role"]),
                    provider_message_id=provider_message_id,
                ),
            )
        return cast(dict[str, Any], self._fetch_by_id(event_id))

    def has_event(self, *, mailbox_role: str, provider_message_id: str) -> bool:
        """Return whether an event with this provider message ID is recorded for the role."""
        return (
            self._fetch_by_provider_message_id(
                mailbox_role=mailbox_role, provider_message_id=provider_message_id
            )
            is not None
        )

    def list_events(self, *, classification: str | None = None) -> list[dict[str, Any]]:
        """Return inbound events in insertion order, optionally filtered by class."""
        if classification is None:
            rows = self._fetch_all(
                "SELECT * FROM mail_inbound_events ORDER BY created_at, id",
                (),
            )
        else:
            rows = self._fetch_all(
                """
                SELECT * FROM mail_inbound_events
                WHERE classification = ?
                ORDER BY created_at, id
                """,
                (classification,),
            )
        return rows

    def _ensure_schema(self) -> None:
        with self._lock:
            self._conn.executescript(INBOUND_SCHEMA_SQL)
            self._conn.execute(
                UPSERT_INBOUND_SCHEMA_VERSION_SQL,
                (INBOUND_SCHEMA_VERSION, _now()),
            )
            self._conn.commit()

    def _fetch_by_id(self, event_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM mail_inbound_events WHERE id = ?",
                (event_id,),
            ).fetchone()
        return _row_to_event(row) if row is not None else None

    def _fetch_by_provider_message_id(
        self,
        *,
        mailbox_role: str,
        provider_message_id: str,
    ) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT * FROM mail_inbound_events
                WHERE mailbox_role = ? AND provider_message_id = ?
                """,
                (mailbox_role, provider_message_id),
            ).fetchone()
        return _row_to_event(row) if row is not None else None

    def _fetch_all(self, query: str, parameters: tuple[object, ...]) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(query, parameters).fetchall()
        return [_row_to_event(row) for row in rows]


def _row_to_event(row: sqlite3.Row) -> dict[str, Any]:
    event = dict(zip(row.keys(), row, strict=True))
    event["has_attachments"] = bool(event["has_attachments"])
    event["action_required"] = bool(event["action_required"])
    event["auto_executed"] = bool(event["auto_executed"])
    event["metadata"] = json.loads(str(event.pop("metadata_json")))
    return event


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _bool_int(value: object) -> int:
    return 1 if bool(value) else 0


def _int_value(value: object) -> int:
    if isinstance(value, int):
        return value
    if isinstance(value, str | float):
        return int(value)
    return 0


def _optional_str(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None
