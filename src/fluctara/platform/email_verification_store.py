# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Email verification store
"""Hash-only SQLite store for email verification tokens."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import sqlite3
import threading
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fluctara.platform.email_identity import normalise_email as _normalise_email
from fluctara.platform.sqlite_paths import (
    SchemaCheck,
    adopt_thread_connection,
    close_with_owner,
    ensure_sqlite_parent,
    release_thread_connection,
    sqlite_bootstrap,
)

EMAIL_VERIFICATION_SCHEMA_VERSION = 1
DEFAULT_EMAIL_VERIFICATION_TTL_SECONDS = 24 * 60 * 60

_CREATE_SCHEMA_VERSION = """
CREATE TABLE IF NOT EXISTS schema_version (
    component TEXT PRIMARY KEY,
    version INTEGER NOT NULL,
    updated_at TEXT NOT NULL
)
"""

_CREATE_TOKENS = """
CREATE TABLE IF NOT EXISTS email_verification_tokens (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    email TEXT NOT NULL,
    token_hash TEXT NOT NULL UNIQUE,
    lookup_hash TEXT NOT NULL UNIQUE,
    purpose TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    consumed_at TEXT,
    created_at TEXT NOT NULL,
    requested_ip_hash TEXT,
    user_agent_hash TEXT
)
"""

_CREATE_EVENTS = """
CREATE TABLE IF NOT EXISTS email_verification_events (
    id TEXT PRIMARY KEY,
    token_id TEXT NOT NULL,
    user_id TEXT NOT NULL,
    email TEXT NOT NULL,
    purpose TEXT NOT NULL,
    event_type TEXT NOT NULL,
    created_at TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    FOREIGN KEY(token_id) REFERENCES email_verification_tokens(id)
)
"""

_CREATE_CONTEXT_INDEX = """
CREATE INDEX IF NOT EXISTS idx_email_verification_context
ON email_verification_tokens (user_id, email, purpose, consumed_at, expires_at)
"""


@dataclass(frozen=True)
class IssuedEmailVerificationToken:
    """Verification token returned only at issuance time for email delivery."""

    id: str
    user_id: str
    email: str
    purpose: str
    raw_token: str
    token_hash: str
    expires_at: str
    created_at: str


@dataclass(frozen=True)
class ConsumedEmailVerificationToken:
    """Verified token consumption record without raw token material."""

    id: str
    user_id: str
    email: str
    purpose: str
    consumed_at: str


def _now_iso() -> str:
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


class EmailVerificationStore:
    """SQLite-backed store for registration and account email verification."""

    def __init__(self, db_path: str | Path = ":memory:") -> None:
        """Open the store at ``db_path`` (one shared connection for ``":memory:"``)."""
        self._db_path = str(db_path)
        self._in_memory = self._db_path == ":memory:"
        self._lock = threading.RLock()
        if self._in_memory:
            self._shared = sqlite3.connect(":memory:", check_same_thread=False)
            close_with_owner(self, self._shared)
            self._shared.row_factory = sqlite3.Row
            self._ensure_schema(self._shared)
        else:
            self._local = threading.local()
            self._schema = SchemaCheck(self._db_path)
            ensure_sqlite_parent(self._db_path)
            self._conn()

    def issue(
        self,
        *,
        user_id: str,
        email: str,
        purpose: str,
        ttl_seconds: int = DEFAULT_EMAIL_VERIFICATION_TTL_SECONDS,
        expires_at: datetime | None = None,
        requested_ip_hash: str | None = None,
        user_agent_hash: str | None = None,
    ) -> IssuedEmailVerificationToken:
        """Create a single-use verification token and persist only hashes."""
        normalised_email = _normalise_email(email)
        raw_token = secrets.token_urlsafe(48)
        token_id = uuid.uuid4().hex
        created_at = _now_iso()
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
            conn = self._conn()
            conn.execute(
                """
                INSERT INTO email_verification_tokens (
                    id, user_id, email, token_hash, lookup_hash, purpose,
                    expires_at, consumed_at, created_at, requested_ip_hash,
                    user_agent_hash
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)
                """,
                (
                    token_id,
                    user_id,
                    normalised_email,
                    token_hash,
                    lookup_hash,
                    purpose,
                    expires_iso,
                    created_at,
                    requested_ip_hash,
                    user_agent_hash,
                ),
            )
            self._append_event(
                conn,
                token_id=token_id,
                user_id=user_id,
                email=normalised_email,
                purpose=purpose,
                event_type="issued",
            )
            conn.commit()
        return IssuedEmailVerificationToken(
            id=token_id,
            user_id=user_id,
            email=normalised_email,
            purpose=purpose,
            raw_token=raw_token,
            token_hash=token_hash,
            expires_at=expires_iso,
            created_at=created_at,
        )

    def is_valid(
        self,
        *,
        raw_token: str,
        user_id: str,
        email: str,
        purpose: str,
        now: datetime | None = None,
    ) -> bool:
        """Check whether a token is unexpired, unconsumed, and context-matched.

        Does not consume the token; intended for multi-step ceremonies such as
        passkey recovery where consumption occurs atomically on verification.

        Parameters
        ----------
        raw_token : str
            Token presented by the caller.
        user_id : str
            Expected owning account identifier.
        email : str
            Expected account email address.
        purpose : str
            Expected token purpose label.
        now : datetime | None
            Evaluation timestamp (defaults to current UTC time).
            Optional.

        Returns
        -------
        bool
            ``True`` when the token is currently eligible for consumption.
        """
        normalised_email = _normalise_email(email)
        checked_at = _normalise_datetime(now or datetime.now(UTC))
        lookup_hash = _hash_raw_token(raw_token)
        token_hash = _hash_context_token(
            raw_token,
            user_id=user_id,
            email=normalised_email,
            purpose=purpose,
        )
        with self._lock:
            row = (
                self._conn()
                .execute(
                    "SELECT user_id, email, purpose, token_hash, consumed_at, expires_at "
                    "FROM email_verification_tokens WHERE lookup_hash = ?",
                    (lookup_hash,),
                )
                .fetchone()
            )
        if row is None:
            return False
        if not hmac.compare_digest(str(row["token_hash"]), token_hash) or (
            row["user_id"],
            row["email"],
            row["purpose"],
        ) != (user_id, normalised_email, purpose):
            return False
        if row["consumed_at"]:
            return False
        return datetime.fromisoformat(row["expires_at"]) >= checked_at

    def consume(
        self,
        *,
        raw_token: str,
        user_id: str,
        email: str,
        purpose: str,
        now: datetime | None = None,
    ) -> ConsumedEmailVerificationToken | None:
        """Consume a matching unexpired token once and invalidate siblings."""
        normalised_email = _normalise_email(email)
        checked_at = _normalise_datetime(now or datetime.now(UTC))
        lookup_hash = _hash_raw_token(raw_token)
        token_hash = _hash_context_token(
            raw_token,
            user_id=user_id,
            email=normalised_email,
            purpose=purpose,
        )
        with self._lock:
            conn = self._conn()
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    """
                    SELECT *
                    FROM email_verification_tokens
                    WHERE lookup_hash = ?
                    """,
                    (lookup_hash,),
                ).fetchone()
                if row is None:
                    conn.rollback()
                    return None
                if not hmac.compare_digest(str(row["token_hash"]), token_hash) or (
                    row["user_id"],
                    row["email"],
                    row["purpose"],
                ) != (user_id, normalised_email, purpose):
                    self._append_event_for_row(conn, row, "context_mismatch")
                    conn.commit()
                    return None
                if row["consumed_at"]:
                    conn.rollback()
                    return None
                if datetime.fromisoformat(row["expires_at"]) < checked_at:
                    self._append_event_for_row(conn, row, "expired")
                    conn.commit()
                    return None

                consumed_at = checked_at.isoformat()
                upd = conn.execute(
                    """
                    UPDATE email_verification_tokens
                    SET consumed_at = ?
                    WHERE id = ? AND consumed_at IS NULL
                    """,
                    (consumed_at, row["id"]),
                )
                if upd.rowcount != 1:
                    conn.rollback()
                    return None
                self._append_event_for_row(conn, row, "consumed")
                siblings = conn.execute(
                    """
                    SELECT *
                    FROM email_verification_tokens
                    WHERE user_id = ?
                      AND email = ?
                      AND purpose = ?
                      AND id != ?
                      AND consumed_at IS NULL
                    """,
                    (user_id, normalised_email, purpose, row["id"]),
                ).fetchall()
                for sibling in siblings:
                    conn.execute(
                        """
                        UPDATE email_verification_tokens
                        SET consumed_at = ?
                        WHERE id = ? AND consumed_at IS NULL
                        """,
                        (consumed_at, sibling["id"]),
                    )
                    self._append_event_for_row(conn, sibling, "invalidated")
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return ConsumedEmailVerificationToken(
            id=str(row["id"]),
            user_id=user_id,
            email=normalised_email,
            purpose=purpose,
            consumed_at=consumed_at,
        )

    def list_events(self, token_id: str) -> list[dict[str, Any]]:
        """Return audit events for a token in insertion order."""
        conn = self._conn()
        rows = conn.execute(
            """
            SELECT id, token_id, user_id, email, purpose, event_type, created_at,
                   metadata_json
            FROM email_verification_events
            WHERE token_id = ?
            ORDER BY rowid
            """,
            (token_id,),
        ).fetchall()
        return [
            {
                "id": row["id"],
                "token_id": row["token_id"],
                "user_id": row["user_id"],
                "email": row["email"],
                "purpose": row["purpose"],
                "event_type": row["event_type"],
                "created_at": row["created_at"],
                "metadata": json.loads(row["metadata_json"]),
            }
            for row in rows
        ]

    def has_recent_issue(
        self,
        *,
        user_id: str,
        email: str,
        purpose: str,
        since: datetime,
    ) -> bool:
        """Return whether a matching unconsumed token was issued after ``since``."""
        normalised_since = _normalise_datetime(since).isoformat()
        row = (
            self._conn()
            .execute(
                """
            SELECT id
            FROM email_verification_tokens
            WHERE user_id = ?
              AND email = ?
              AND purpose = ?
              AND consumed_at IS NULL
              AND created_at >= ?
            LIMIT 1
            """,
                (user_id, _normalise_email(email), purpose, normalised_since),
            )
            .fetchone()
        )
        return row is not None

    def issue_count_since(
        self,
        *,
        user_id: str,
        email: str,
        purpose: str,
        since: datetime,
    ) -> int:
        """Count matching tokens issued after ``since`` for resend throttling."""
        normalised_since = _normalise_datetime(since).isoformat()
        row = (
            self._conn()
            .execute(
                """
            SELECT COUNT(*)
            FROM email_verification_tokens
            WHERE user_id = ?
              AND email = ?
              AND purpose = ?
              AND created_at >= ?
            """,
                (user_id, _normalise_email(email), purpose, normalised_since),
            )
            .fetchone()
        )
        return int(row[0])

    def close(self) -> None:
        """Close the current SQLite connection owned by this store."""
        if self._in_memory:
            self._shared.close()
            return
        release_thread_connection(self._local)

    def _conn(self) -> sqlite3.Connection:
        """Publish the thread connection only after its schema is ready."""
        if self._in_memory:
            return self._shared
        conn = getattr(getattr(self, "_local", None), "conn", None)
        if conn is None:
            conn = sqlite3.connect(self._db_path, timeout=5.0, check_same_thread=False)
            with sqlite_bootstrap(conn):
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA busy_timeout = 5000")
                self._schema.run(conn, self._ensure_schema)
            adopt_thread_connection(self._local, conn, self)
        return conn

    def _ensure_schema(self, conn: sqlite3.Connection) -> None:
        conn.execute(_CREATE_SCHEMA_VERSION)
        conn.execute(_CREATE_TOKENS)
        conn.execute(_CREATE_EVENTS)
        conn.execute(_CREATE_CONTEXT_INDEX)
        conn.execute(
            """
            INSERT INTO schema_version (component, version, updated_at)
            VALUES ('email_verification', ?, ?)
            ON CONFLICT(component) DO UPDATE SET
                version = excluded.version,
                updated_at = excluded.updated_at
            """,
            (EMAIL_VERIFICATION_SCHEMA_VERSION, _now_iso()),
        )
        conn.commit()

    def _append_event_for_row(
        self, conn: sqlite3.Connection, row: sqlite3.Row, event_type: str
    ) -> None:
        self._append_event(
            conn,
            token_id=str(row["id"]),
            user_id=str(row["user_id"]),
            email=str(row["email"]),
            purpose=str(row["purpose"]),
            event_type=event_type,
        )

    def _append_event(
        self,
        conn: sqlite3.Connection,
        *,
        token_id: str,
        user_id: str,
        email: str,
        purpose: str,
        event_type: str,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        conn.execute(
            """
            INSERT INTO email_verification_events (
                id, token_id, user_id, email, purpose, event_type, created_at,
                metadata_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                uuid.uuid4().hex,
                token_id,
                user_id,
                email,
                purpose,
                event_type,
                _now_iso(),
                json.dumps(metadata or {}, sort_keys=True),
            ),
        )
