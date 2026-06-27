# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SQLite Mail Store
"""SQLite persistence for sender identities, templates, outbox, and mail events."""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from fluctara.mail.schema import MAIL_SCHEMA_SQL, MAIL_SCHEMA_VERSION, UPSERT_SCHEMA_VERSION_SQL


class SQLiteMailStore:
    """Persist mail policy and outbox state in a dedicated SQLite database."""

    def __init__(self, path: str) -> None:
        self._path = path
        self._lock = threading.RLock()
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._ensure_schema()

    @property
    def path(self) -> str:
        """Return the SQLite database path backing this store."""
        return self._path

    def close(self) -> None:
        """Close the SQLite connection."""
        with self._lock:
            self._conn.close()

    def upsert_identity(self, identity: Mapping[str, object]) -> None:
        """Insert or update a sender identity role."""
        now = _now()
        self._execute(
            """
            INSERT INTO mail_identities (
                id, role, from_email, reply_to_email, display_name, transport,
                active, created_at, updated_at
            )
            VALUES (
                :id, :role, :from_email, :reply_to_email, :display_name,
                :transport, :active, :created_at, :updated_at
            )
            ON CONFLICT(role) DO UPDATE SET
                from_email = excluded.from_email,
                reply_to_email = excluded.reply_to_email,
                display_name = excluded.display_name,
                transport = excluded.transport,
                active = excluded.active,
                updated_at = excluded.updated_at
            """,
            {
                **identity,
                "active": _bool_int(identity.get("active", True)),
                "created_at": now,
                "updated_at": now,
            },
        )

    def get_identity(self, role: str) -> dict[str, Any] | None:
        """Return a sender identity by role."""
        return self._fetch_one("SELECT * FROM mail_identities WHERE role = ?", (role,))

    def upsert_template(self, template: Mapping[str, object]) -> None:
        """Insert or update an approved-template record."""
        now = _now()
        required_variables = _string_list(template.get("required_variables", []))
        self._execute(
            """
            INSERT INTO mail_templates (
                id, key, class, locale, subject_template, text_template,
                html_template, required_variables_json, legal_basis,
                requires_consent, requires_unsubscribe, approved, version,
                created_at, updated_at
            )
            VALUES (
                :id, :key, :class, :locale, :subject_template, :text_template,
                :html_template, :required_variables_json, :legal_basis,
                :requires_consent, :requires_unsubscribe, :approved, :version,
                :created_at, :updated_at
            )
            ON CONFLICT(key, locale) DO UPDATE SET
                class = excluded.class,
                subject_template = excluded.subject_template,
                text_template = excluded.text_template,
                html_template = excluded.html_template,
                required_variables_json = excluded.required_variables_json,
                legal_basis = excluded.legal_basis,
                requires_consent = excluded.requires_consent,
                requires_unsubscribe = excluded.requires_unsubscribe,
                approved = excluded.approved,
                version = excluded.version,
                updated_at = excluded.updated_at
            """,
            {
                **template,
                "class": str(template.get("message_class", template.get("class", ""))),
                "required_variables_json": json.dumps(required_variables, sort_keys=True),
                "requires_consent": _bool_int(template.get("requires_consent", False)),
                "requires_unsubscribe": _bool_int(template.get("requires_unsubscribe", False)),
                "approved": _bool_int(template.get("approved", False)),
                "created_at": now,
                "updated_at": now,
            },
        )

    def set_template_approval(self, key: str, *, approved: bool, locale: str = "en") -> None:
        """Update approval state for a template key and locale."""
        self._execute(
            """
            UPDATE mail_templates
            SET approved = ?, updated_at = ?
            WHERE key = ? AND locale = ?
            """,
            (_bool_int(approved), _now(), key, locale),
        )

    def get_template(self, key: str, locale: str) -> dict[str, Any] | None:
        """Return a template for a key and locale, falling back to English."""
        row = self._fetch_one(
            """
            SELECT * FROM mail_templates
            WHERE key = ? AND locale IN (?, 'en')
            ORDER BY CASE WHEN locale = ? THEN 0 ELSE 1 END
            LIMIT 1
            """,
            (key, locale, locale),
        )
        if row is not None:
            row["required_variables"] = json.loads(str(row.pop("required_variables_json")))
            row["approved"] = bool(row["approved"])
            row["requires_consent"] = bool(row["requires_consent"])
            row["requires_unsubscribe"] = bool(row["requires_unsubscribe"])
        return row

    def record_consent(
        self,
        *,
        user_id: str,
        email: str,
        purpose: str,
        granted: bool,
        source: str,
        consent_text_hash: str | None = None,
    ) -> str:
        """Append a consent decision for a user and email purpose."""
        consent_id = f"consent-{uuid.uuid4().hex}"
        self._execute(
            """
            INSERT INTO mail_consents (
                id, user_id, email, purpose, granted, source, consent_text_hash,
                created_at, withdrawn_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                consent_id,
                user_id,
                _normalise_email(email),
                purpose,
                _bool_int(granted),
                source,
                consent_text_hash,
                _now(),
                None if granted else _now(),
            ),
        )
        return consent_id

    def has_consent(self, *, user_id: str | None, email: str, purpose: str) -> bool:
        """Return whether the latest matching consent grants a purpose."""
        row = self._fetch_one(
            """
            SELECT granted, withdrawn_at
            FROM mail_consents
            WHERE email = ? AND purpose = ? AND (? IS NULL OR user_id = ?)
            ORDER BY created_at DESC, id DESC
            LIMIT 1
            """,
            (_normalise_email(email), purpose, user_id, user_id),
        )
        return row is not None and bool(row["granted"]) and row["withdrawn_at"] is None

    def get_preferences(self, user_id: str) -> dict[str, Any]:
        """Return persisted mail preferences or reviewed safe defaults."""
        row = self._fetch_one(
            """
            SELECT * FROM mail_preferences
            WHERE user_id = ?
            """,
            (user_id,),
        )
        if row is None:
            return _default_preferences(user_id)
        return _decode_preferences(row)

    def upsert_preferences(self, user_id: str, updates: Mapping[str, object]) -> dict[str, Any]:
        """Merge and persist a user's mail preferences."""
        preferences = self.get_preferences(user_id)
        for key, value in updates.items():
            if key in preferences:
                preferences[key] = value
        now = _now()
        self._execute(
            """
            INSERT INTO mail_preferences (
                user_id, security_enabled, account_enabled, billing_enabled,
                product_notice_enabled, digest_enabled, research_enabled,
                marketing_enabled, preferred_locale, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                security_enabled = excluded.security_enabled,
                account_enabled = excluded.account_enabled,
                billing_enabled = excluded.billing_enabled,
                product_notice_enabled = excluded.product_notice_enabled,
                digest_enabled = excluded.digest_enabled,
                research_enabled = excluded.research_enabled,
                marketing_enabled = excluded.marketing_enabled,
                preferred_locale = excluded.preferred_locale,
                updated_at = excluded.updated_at
            """,
            (
                user_id,
                _bool_int(preferences["security_enabled"]),
                _bool_int(preferences["account_enabled"]),
                _bool_int(preferences["billing_enabled"]),
                _bool_int(preferences["product_notice_enabled"]),
                _bool_int(preferences["digest_enabled"]),
                _bool_int(preferences["research_enabled"]),
                _bool_int(preferences["marketing_enabled"]),
                str(preferences["preferred_locale"]),
                now,
            ),
        )
        return self.get_preferences(user_id)

    def add_suppression(
        self,
        *,
        email: str,
        scope: str,
        reason: str,
        source: str,
        expires_at: str | None = None,
    ) -> str:
        """Add or replace a suppression entry for an email and scope."""
        suppression_id = f"suppression-{uuid.uuid4().hex}"
        self._execute(
            """
            INSERT INTO mail_suppressions (
                id, email, scope, reason, source, created_at, expires_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(email, scope) DO UPDATE SET
                reason = excluded.reason,
                source = excluded.source,
                created_at = excluded.created_at,
                expires_at = excluded.expires_at
            """,
            (suppression_id, _normalise_email(email), scope, reason, source, _now(), expires_at),
        )
        return suppression_id

    def is_suppressed(self, *, email: str, scope: str) -> bool:
        """Return whether an email is currently suppressed for a scope."""
        now = _now()
        row = self._fetch_one(
            """
            SELECT id FROM mail_suppressions
            WHERE email = ?
              AND scope IN (?, 'global')
              AND (expires_at IS NULL OR expires_at > ?)
            LIMIT 1
            """,
            (_normalise_email(email), scope, now),
        )
        return row is not None

    def enqueue_message(self, message: Mapping[str, object]) -> dict[str, Any]:
        """Insert an outbox row idempotently and return the persisted row."""
        message_id = str(message["id"])
        now = _now()
        with self._lock:
            cursor = self._conn.execute(
                """
                INSERT OR IGNORE INTO mail_outbox (
                    id, user_id, to_email, sender_role, from_email, reply_to_email,
                    template_key, template_version, class, locale, subject,
                    body_hash, metadata_json, idempotency_key, status, priority,
                    scheduled_at, attempts, next_attempt_at, last_error,
                    provider_message_id, sent_at, delivered_at, bounced_at,
                    complained_at, created_at, updated_at
                )
                VALUES (
                    :id, :user_id, :to_email, :sender_role, :from_email, :reply_to_email,
                    :template_key, :template_version, :class, :locale, :subject,
                    :body_hash, :metadata_json, :idempotency_key, 'queued', :priority,
                    :scheduled_at, 0, NULL, NULL, NULL, NULL, NULL, NULL, NULL,
                    :created_at, :updated_at
                )
                """,
                {
                    **message,
                    "to_email": _normalise_email(str(message["to_email"])),
                    "metadata_json": json.dumps(message.get("metadata", {}), sort_keys=True),
                    "priority": _int_value(message.get("priority", 100), fallback=100),
                    "scheduled_at": str(message.get("scheduled_at", now)),
                    "created_at": now,
                    "updated_at": now,
                },
            )
            inserted = cursor.rowcount == 1
            if inserted:
                self._insert_event_locked(
                    outbox_id=message_id,
                    event_type="queued",
                    provider_event_id=None,
                    payload_hash=None,
                )
        self._conn.commit()
        idempotency_key = str(message["idempotency_key"])
        row = self.get_outbox_by_idempotency_key(idempotency_key)
        return cast(dict[str, Any], row)

    def get_outbox(self, outbox_id: str) -> dict[str, Any] | None:
        """Return an outbox row by ID."""
        return self._decode_outbox(
            self._fetch_one("SELECT * FROM mail_outbox WHERE id = ?", (outbox_id,))
        )

    def get_outbox_by_idempotency_key(self, idempotency_key: str) -> dict[str, Any] | None:
        """Return an outbox row by idempotency key."""
        return self._decode_outbox(
            self._fetch_one(
                "SELECT * FROM mail_outbox WHERE idempotency_key = ?",
                (idempotency_key,),
            )
        )

    def list_outbox(self, *, status: str | None = None) -> list[dict[str, Any]]:
        """Return outbox rows, optionally filtered by delivery status."""
        if status is None:
            rows = self._fetch_all("SELECT * FROM mail_outbox ORDER BY created_at, id", ())
        else:
            rows = self._fetch_all(
                "SELECT * FROM mail_outbox WHERE status = ? ORDER BY created_at, id",
                (status,),
            )
        return [row for row in (self._decode_outbox(row) for row in rows) if row is not None]

    def next_queued(self) -> dict[str, Any] | None:
        """Return the next queued outbox row due for delivery."""
        return self._decode_outbox(
            self._fetch_one(
                """
                SELECT * FROM mail_outbox
                WHERE status = 'queued' AND scheduled_at <= ?
                ORDER BY priority ASC, scheduled_at ASC, created_at ASC
                LIMIT 1
                """,
                (_now(),),
            )
        )

    def mark_sent(self, outbox_id: str, provider_message_id: str, event_type: str) -> None:
        """Mark an outbox row as sent and append a delivery event."""
        now = _now()
        with self._lock:
            self._conn.execute(
                """
                UPDATE mail_outbox
                SET status = 'sent',
                    provider_message_id = ?,
                    sent_at = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (provider_message_id, now, now, outbox_id),
            )
            self._insert_event_locked(
                outbox_id=outbox_id,
                event_type=event_type,
                provider_event_id=provider_message_id,
                payload_hash=None,
            )
            self._conn.commit()

    def mark_failed(self, outbox_id: str, error: str) -> None:
        """Mark a delivery attempt as failed with bounded error metadata."""
        now = _now()
        self._execute(
            """
            UPDATE mail_outbox
            SET status = 'failed',
                attempts = attempts + 1,
                last_error = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (error[:500], now, outbox_id),
        )

    def list_events(self, outbox_id: str) -> list[dict[str, Any]]:
        """Return mail events for an outbox row in creation order."""
        return self._fetch_all(
            "SELECT * FROM mail_events WHERE outbox_id = ? ORDER BY created_at, id",
            (outbox_id,),
        )

    def _ensure_schema(self) -> None:
        with self._lock:
            self._conn.executescript(MAIL_SCHEMA_SQL)
            self._conn.execute(
                UPSERT_SCHEMA_VERSION_SQL,
                (MAIL_SCHEMA_VERSION, _now()),
            )
            self._conn.commit()

    def _insert_event_locked(
        self,
        *,
        outbox_id: str,
        event_type: str,
        provider_event_id: str | None,
        payload_hash: str | None,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO mail_events (
                id, outbox_id, event_type, provider_event_id, payload_hash, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                f"event-{uuid.uuid4().hex}",
                outbox_id,
                event_type,
                provider_event_id,
                payload_hash,
                _now(),
            ),
        )

    def _execute(self, query: str, parameters: Mapping[str, object] | tuple[object, ...]) -> None:
        with self._lock:
            self._conn.execute(query, parameters)
            self._conn.commit()

    def _fetch_one(
        self,
        query: str,
        parameters: tuple[object, ...],
    ) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(query, parameters).fetchone()
        return _row_to_dict(row) if row is not None else None

    def _fetch_all(
        self,
        query: str,
        parameters: tuple[object, ...],
    ) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(query, parameters).fetchall()
        return [_row_to_dict(row) for row in rows]

    def _decode_outbox(self, row: dict[str, Any] | None) -> dict[str, Any] | None:
        if row is None:
            return None
        row["metadata"] = json.loads(str(row.pop("metadata_json")))
        return row


def _row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    return dict(zip(row.keys(), row, strict=True))


def _default_preferences(user_id: str) -> dict[str, Any]:
    return {
        "user_id": user_id,
        "security_enabled": True,
        "account_enabled": True,
        "billing_enabled": True,
        "product_notice_enabled": True,
        "digest_enabled": False,
        "research_enabled": False,
        "marketing_enabled": False,
        "preferred_locale": "en",
        "updated_at": None,
    }


def _decode_preferences(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "user_id": str(row["user_id"]),
        "security_enabled": bool(row["security_enabled"]),
        "account_enabled": bool(row["account_enabled"]),
        "billing_enabled": bool(row["billing_enabled"]),
        "product_notice_enabled": bool(row["product_notice_enabled"]),
        "digest_enabled": bool(row["digest_enabled"]),
        "research_enabled": bool(row["research_enabled"]),
        "marketing_enabled": bool(row["marketing_enabled"]),
        "preferred_locale": str(row["preferred_locale"]),
        "updated_at": row["updated_at"],
    }


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _bool_int(value: object) -> int:
    return 1 if bool(value) else 0


def _normalise_email(email: str) -> str:
    return email.strip().lower()


def _string_list(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, Iterable):
        return [str(item) for item in value]
    return []


def _int_value(value: object, *, fallback: int) -> int:
    if isinstance(value, int | str | float):
        return int(value)
    return fallback
