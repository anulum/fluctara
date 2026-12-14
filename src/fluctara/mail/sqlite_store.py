# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SQLite Mail Store
"""SQLite persistence for sender identities, templates, outbox, and mail events."""

from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import threading
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

from fluctara.mail.schema import MAIL_SCHEMA_SQL, MAIL_SCHEMA_VERSION, UPSERT_SCHEMA_VERSION_SQL
from fluctara.platform.sqlite_paths import close_with_owner, sqlite_bootstrap

DEFAULT_MAIL_UNSUBSCRIBE_TOKEN_TTL_SECONDS = 180 * 24 * 60 * 60


@dataclass(frozen=True)
class IssuedMailUnsubscribeToken:
    """Unsubscribe token returned only at issuance time for email rendering."""

    id: str
    user_id: str
    email: str
    purpose: str
    raw_token: str
    token_hash: str
    lookup_hash: str
    expires_at: str
    created_at: str


@dataclass(frozen=True)
class ConsumedMailUnsubscribeToken:
    """Consumed unsubscribe token context without raw token material."""

    id: str
    user_id: str
    email: str
    purpose: str
    consumed_at: str


class SQLiteMailStore:
    """Persist mail policy and outbox state in a dedicated SQLite database."""

    def __init__(self, path: str) -> None:
        """Open (or create) the mail tables in the SQLite database at ``path``."""
        self._path = path
        self._lock = threading.RLock()
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        close_with_owner(self, self._conn)
        with sqlite_bootstrap(self._conn):
            self._conn.row_factory = sqlite3.Row
            self._configure_connection()
            self._ensure_schema()

    @property
    def path(self) -> str:
        """Return the SQLite database path backing this store."""
        return self._path

    def _configure_connection(self) -> None:
        """Make the outbox safe for a separate enqueue process and drain process.

        The API server appends outbox rows while a separate delivery process
        drains them, so the database is reached by two operating-system writers.
        ``busy_timeout`` makes a competing writer wait for the lock instead of
        raising ``database is locked`` on first contention, and write-ahead
        logging keeps readers non-blocking against the active writer for
        file-backed databases. An in-memory database has a single owner and does
        not support WAL, so only the busy timeout is applied there.
        """
        self._conn.execute("PRAGMA busy_timeout = 5000")
        if self._path != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")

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
        """Add or replace a suppression entry for an email and scope; return its stored ID.

        Replacing an existing entry keeps that entry's ID, which is the one returned.
        """
        suppression_id = f"suppression-{uuid.uuid4().hex}"
        email = _normalise_email(email)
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
            (suppression_id, email, scope, reason, source, _now(), expires_at),
        )
        row = self._fetch_one(
            "SELECT id FROM mail_suppressions WHERE email = ? AND scope = ?", (email, scope)
        )
        return str(row["id"]) if row is not None else suppression_id

    def has_sent_to(self, email: str) -> bool:
        """Return whether an outbox message to ``email`` has been sent."""
        row = self._fetch_one(
            "SELECT 1 FROM mail_outbox WHERE to_email = ? AND sent_at IS NOT NULL LIMIT 1",
            (_normalise_email(email),),
        )
        return row is not None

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

    def issue_unsubscribe_token(
        self,
        *,
        user_id: str,
        email: str,
        purpose: str,
        ttl_seconds: int = DEFAULT_MAIL_UNSUBSCRIBE_TOKEN_TTL_SECONDS,
        expires_at: datetime | None = None,
        source_outbox_id: str | None = None,
    ) -> IssuedMailUnsubscribeToken:
        """Create a hash-only public unsubscribe token for one optional purpose."""
        normalised_email = _normalise_email(email)
        raw_token = secrets.token_urlsafe(48)
        token_id = f"unsubscribe-{uuid.uuid4().hex}"
        created_at = _now()
        expires = expires_at or datetime.now(UTC) + timedelta(seconds=ttl_seconds)
        expires_iso = _normalise_datetime(expires).isoformat()
        token_hash = _hash_context_token(
            raw_token,
            user_id=user_id,
            email=normalised_email,
            purpose=purpose,
        )
        lookup_hash = _hash_raw_token(raw_token)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO mail_unsubscribe_tokens (
                    id, user_id, email, purpose, token_hash, lookup_hash,
                    expires_at, consumed_at, created_at, source_outbox_id
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
                """,
                (
                    token_id,
                    user_id,
                    normalised_email,
                    purpose,
                    token_hash,
                    lookup_hash,
                    expires_iso,
                    created_at,
                    source_outbox_id,
                ),
            )
            self._insert_unsubscribe_event_locked(
                token_id=token_id,
                user_id=user_id,
                email=normalised_email,
                purpose=purpose,
                event_type="issued",
                metadata={},
            )
            self._conn.commit()
        return IssuedMailUnsubscribeToken(
            id=token_id,
            user_id=user_id,
            email=normalised_email,
            purpose=purpose,
            raw_token=raw_token,
            token_hash=token_hash,
            lookup_hash=lookup_hash,
            expires_at=expires_iso,
            created_at=created_at,
        )

    def consume_unsubscribe_token(
        self,
        raw_token: str,
        *,
        now: datetime | None = None,
    ) -> ConsumedMailUnsubscribeToken | None:
        """Consume an unexpired public unsubscribe token once."""
        checked_at = _normalise_datetime(now or datetime.now(UTC))
        lookup_hash = _hash_raw_token(raw_token)
        with self._lock:
            row = self._conn.execute(
                """
                SELECT *
                FROM mail_unsubscribe_tokens
                WHERE lookup_hash = ?
                """,
                (lookup_hash,),
            ).fetchone()
            if row is None:
                return None
            token_hash = _hash_context_token(
                raw_token,
                user_id=str(row["user_id"]),
                email=str(row["email"]),
                purpose=str(row["purpose"]),
            )
            if row["token_hash"] != token_hash:
                self._insert_unsubscribe_event_for_row(row, "context_mismatch")
                self._conn.commit()
                return None
            if row["consumed_at"]:
                return None
            if datetime.fromisoformat(str(row["expires_at"])) < checked_at:
                self._insert_unsubscribe_event_for_row(row, "expired")
                self._conn.commit()
                return None

            consumed_at = checked_at.isoformat()
            self._conn.execute(
                """
                UPDATE mail_unsubscribe_tokens
                SET consumed_at = ?
                WHERE id = ? AND consumed_at IS NULL
                """,
                (consumed_at, row["id"]),
            )
            self._insert_unsubscribe_event_for_row(row, "consumed")
            siblings = self._conn.execute(
                """
                SELECT *
                FROM mail_unsubscribe_tokens
                WHERE user_id = ?
                  AND email = ?
                  AND purpose = ?
                  AND id != ?
                  AND consumed_at IS NULL
                """,
                (row["user_id"], row["email"], row["purpose"], row["id"]),
            ).fetchall()
            for sibling in siblings:
                self._conn.execute(
                    """
                    UPDATE mail_unsubscribe_tokens
                    SET consumed_at = ?
                    WHERE id = ? AND consumed_at IS NULL
                    """,
                    (consumed_at, sibling["id"]),
                )
                self._insert_unsubscribe_event_for_row(sibling, "invalidated")
            self._conn.commit()
        return ConsumedMailUnsubscribeToken(
            id=str(row["id"]),
            user_id=str(row["user_id"]),
            email=str(row["email"]),
            purpose=str(row["purpose"]),
            consumed_at=consumed_at,
        )

    def list_unsubscribe_token_events(self, token_id: str) -> list[dict[str, Any]]:
        """Return unsubscribe-token audit events in insertion order."""
        rows = self._fetch_all(
            """
            SELECT id, token_id, user_id, email, purpose, event_type, created_at,
                   metadata_json
            FROM mail_unsubscribe_events
            WHERE token_id = ?
            ORDER BY rowid
            """,
            (token_id,),
        )
        return [
            {
                "id": row["id"],
                "token_id": row["token_id"],
                "user_id": row["user_id"],
                "email": row["email"],
                "purpose": row["purpose"],
                "event_type": row["event_type"],
                "created_at": row["created_at"],
                "metadata": json.loads(str(row["metadata_json"])),
            }
            for row in rows
        ]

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
                    text_body, html_body, body_hash, metadata_json, idempotency_key,
                    status, priority, scheduled_at, attempts, next_attempt_at,
                    last_error, provider_message_id, sent_at, delivered_at,
                    bounced_at, complained_at, created_at, updated_at
                )
                VALUES (
                    :id, :user_id, :to_email, :sender_role, :from_email, :reply_to_email,
                    :template_key, :template_version, :class, :locale, :subject,
                    :text_body, :html_body, :body_hash, :metadata_json,
                    :idempotency_key, 'queued', :priority, :scheduled_at, 0,
                    NULL, NULL, NULL, NULL, NULL, NULL, NULL, :created_at,
                    :updated_at
                )
                """,
                {
                    **message,
                    "to_email": _normalise_email(str(message["to_email"])),
                    "text_body": message.get("text_body"),
                    "html_body": message.get("html_body"),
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

    def next_queued(self, *, now: str | None = None) -> dict[str, Any] | None:
        """Return the next queued outbox row due for delivery.

        ``now`` overrides the due-gate timestamp so the delivery worker can drive
        both the retry schedule and the due-gate from one injected clock, which
        keeps backoff-window behaviour deterministic in tests. It defaults to the
        wall clock and must use the same UTC ISO-8601 format as ``scheduled_at``.
        """
        return self._decode_outbox(
            self._fetch_one(
                """
                SELECT * FROM mail_outbox
                WHERE status = 'queued' AND scheduled_at <= ?
                ORDER BY priority ASC, scheduled_at ASC, created_at ASC
                LIMIT 1
                """,
                (now or _now(),),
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
                    text_body = NULL,
                    html_body = NULL,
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
        """Mark a delivery attempt as permanently failed with bounded metadata.

        This is the terminal dead-letter state used for permanent provider
        rejections and for transient failures that have exhausted the retry
        budget. ``next_queued`` never returns a ``failed`` row, so an operator
        must inspect and requeue it deliberately.
        """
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

    def mark_for_retry(self, outbox_id: str, error: str, retry_at: str) -> None:
        """Requeue a transiently failed row for a later delivery attempt.

        The row returns to ``queued`` with ``scheduled_at`` advanced to
        ``retry_at`` so ``next_queued`` skips it until the backoff window
        elapses, while ``attempts`` and the bounded ``last_error`` are recorded
        so the worker can enforce its maximum-attempts ceiling and operators can
        see why earlier attempts failed. ``retry_at`` is a UTC ISO-8601 string
        produced with the same clock as ``scheduled_at`` so the text comparison
        in ``next_queued`` orders correctly.
        """
        now = _now()
        self._execute(
            """
            UPDATE mail_outbox
            SET status = 'queued',
                attempts = attempts + 1,
                last_error = ?,
                scheduled_at = ?,
                next_attempt_at = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (error[:500], retry_at, retry_at, now, outbox_id),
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
            self._ensure_mail_outbox_body_columns_locked()
            self._conn.execute(
                UPSERT_SCHEMA_VERSION_SQL,
                (MAIL_SCHEMA_VERSION, _now()),
            )
            self._conn.commit()

    def _ensure_mail_outbox_body_columns_locked(self) -> None:
        columns = {
            str(row[1]) for row in self._conn.execute("PRAGMA table_info(mail_outbox)").fetchall()
        }
        if "text_body" not in columns:
            self._conn.execute("ALTER TABLE mail_outbox ADD COLUMN text_body TEXT")
        if "html_body" not in columns:
            self._conn.execute("ALTER TABLE mail_outbox ADD COLUMN html_body TEXT")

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

    def _insert_unsubscribe_event_locked(
        self,
        *,
        token_id: str,
        user_id: str,
        email: str,
        purpose: str,
        event_type: str,
        metadata: Mapping[str, object],
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO mail_unsubscribe_events (
                id, token_id, user_id, email, purpose, event_type, created_at,
                metadata_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                f"event-{uuid.uuid4().hex}",
                token_id,
                user_id,
                email,
                purpose,
                event_type,
                _now(),
                json.dumps(dict(metadata), sort_keys=True),
            ),
        )

    def _insert_unsubscribe_event_for_row(
        self,
        row: sqlite3.Row,
        event_type: str,
    ) -> None:
        self._insert_unsubscribe_event_locked(
            token_id=str(row["id"]),
            user_id=str(row["user_id"]),
            email=str(row["email"]),
            purpose=str(row["purpose"]),
            event_type=event_type,
            metadata={},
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


def _normalise_datetime(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _hash_raw_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _hash_context_token(
    raw_token: str,
    *,
    user_id: str,
    email: str,
    purpose: str,
) -> str:
    payload = "\x1f".join((user_id, email, purpose, raw_token))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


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
