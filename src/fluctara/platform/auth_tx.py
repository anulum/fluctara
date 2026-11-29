# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Shared auth.db atomic security-epoch, refresh-revocation & outbox helper
"""Commit account factor mutations with epoch rotation, revocation, and durable outbox intent."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from fluctara.platform.passkey_records import rotate_passkey_security_epoch

_CREATE_SECURITY_NOTICE_OUTBOX = """
CREATE TABLE IF NOT EXISTS security_notice_outbox (
    event_id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    sent_at TEXT,
    last_error TEXT
)
"""

_CREATE_SECURITY_NOTICE_INDEX = (
    "CREATE INDEX IF NOT EXISTS idx_security_notice_outbox_status "
    "ON security_notice_outbox(status, created_at)"
)


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    """Return whether ``table_name`` exists on ``conn``."""
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def ensure_security_notice_outbox(conn: sqlite3.Connection) -> None:
    """Create the durable ``security_notice_outbox`` table on ``conn`` if absent."""
    conn.execute(_CREATE_SECURITY_NOTICE_OUTBOX)
    conn.execute(_CREATE_SECURITY_NOTICE_INDEX)


def enqueue_security_notice_in_tx(
    conn: sqlite3.Connection,
    *,
    event_id: str,
    user_id: str,
    event_type: str,
) -> None:
    """Persist a pending security-notice outbox intent inside an active transaction."""
    ensure_security_notice_outbox(conn)
    now = datetime.now(UTC).isoformat()
    conn.execute(
        """
        INSERT OR IGNORE INTO security_notice_outbox (
            event_id, user_id, event_type, status, attempts, created_at
        ) VALUES (?, ?, ?, 'pending', 0, ?)
        """,
        (event_id, user_id, event_type, now),
    )


def security_notice_status(conn: sqlite3.Connection, event_id: str) -> str | None:
    """Return the persisted outbox status (``pending`` or ``sent``) for ``event_id``."""
    if not _table_exists(conn, "security_notice_outbox"):
        return None
    row = conn.execute(
        "SELECT status FROM security_notice_outbox WHERE event_id = ?",
        (event_id,),
    ).fetchone()
    return str(row[0]) if row is not None else None


DEFAULT_SECURITY_NOTICE_MAX_ATTEMPTS = 10


def has_pending_security_notices(
    conn: sqlite3.Connection,
    *,
    user_id: str | None = None,
) -> bool:
    """Return whether at least one pending security notice awaits dispatch."""
    if not _table_exists(conn, "security_notice_outbox"):
        return False
    if user_id is None:
        row = conn.execute(
            "SELECT 1 FROM security_notice_outbox WHERE status = 'pending' LIMIT 1"
        ).fetchone()
    else:
        row = conn.execute(
            "SELECT 1 FROM security_notice_outbox WHERE status = 'pending' AND user_id = ? LIMIT 1",
            (user_id,),
        ).fetchone()
    return row is not None


def mark_security_notice_result(
    conn: sqlite3.Connection,
    *,
    event_id: str,
    delivered: bool,
    error: str | None = None,
    max_attempts: int = DEFAULT_SECURITY_NOTICE_MAX_ATTEMPTS,
    permanent_failure: bool = False,
) -> str:
    """Record a delivery attempt outcome on ``security_notice_outbox``.

    Terminal ``"sent"`` status is monotonic across concurrent workers: a late
    failure or duplicate delivery callback never rewinds a sent notice back to
    ``"pending"`` or ``"dead_letter"`` and never inflates its attempt count.
    Returns the resulting durable row status (``"sent"``, ``"pending"``, or
    ``"dead_letter"``).
    """
    ensure_security_notice_outbox(conn)
    now = datetime.now(UTC).isoformat()
    if delivered:
        conn.execute(
            """
            UPDATE security_notice_outbox
            SET status = 'sent',
                attempts = attempts + 1,
                sent_at = COALESCE(sent_at, ?),
                last_error = NULL
            WHERE event_id = ? AND status != 'sent'
            """,
            (now, event_id),
        )
        conn.commit()
        return security_notice_status(conn, event_id) or "sent"

    bounded_max = max(1, max_attempts)
    perm_flag = 1 if permanent_failure else 0
    err_text = (error or "delivery_failed")[:256]
    conn.execute(
        """
        UPDATE security_notice_outbox
        SET status = CASE
                WHEN ? != 0 OR (attempts + 1) >= ? THEN 'dead_letter'
                ELSE 'pending'
            END,
            attempts = attempts + 1,
            last_error = ?
        WHERE event_id = ? AND status = 'pending'
        """,
        (perm_flag, bounded_max, err_text, event_id),
    )
    conn.commit()
    actual = security_notice_status(conn, event_id)
    if actual is not None:
        return actual
    return "dead_letter" if (permanent_failure or bounded_max <= 1) else "pending"


def list_pending_security_notices(
    conn: sqlite3.Connection,
    *,
    user_id: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    """Return durable pending security-notice outbox entries in FIFO order."""
    if not _table_exists(conn, "security_notice_outbox"):
        return []
    if user_id is None:
        rows = conn.execute(
            """
            SELECT event_id, user_id, event_type, status, attempts, created_at, sent_at, last_error
            FROM security_notice_outbox
            WHERE status = 'pending'
            ORDER BY created_at ASC, rowid ASC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT event_id, user_id, event_type, status, attempts, created_at, sent_at, last_error
            FROM security_notice_outbox
            WHERE status = 'pending' AND user_id = ?
            ORDER BY created_at ASC, rowid ASC
            LIMIT ?
            """,
            (user_id, limit),
        ).fetchall()
    return [
        {
            "event_id": str(r[0]),
            "user_id": str(r[1]),
            "event_type": str(r[2]),
            "status": str(r[3]),
            "attempts": int(r[4]),
            "created_at": str(r[5]),
            "sent_at": str(r[6]) if r[6] is not None else None,
            "last_error": str(r[7]) if r[7] is not None else None,
        }
        for r in rows
    ]


def drain_pending_security_notices(
    conn: sqlite3.Connection,
    dispatch: Callable[[dict[str, Any]], bool],
    *,
    user_id: str | None = None,
    limit: int = 100,
    max_attempts: int = DEFAULT_SECURITY_NOTICE_MAX_ATTEMPTS,
) -> tuple[int, int]:
    """Attempt bounded delivery for pending security notices; returns ``(sent, failed)``."""
    sent = 0
    failed = 0
    for item in list_pending_security_notices(conn, user_id=user_id, limit=limit):
        try:
            ok = bool(dispatch(item))
            mark_security_notice_result(
                conn,
                event_id=item["event_id"],
                delivered=ok,
                error=None if ok else "dispatch_returned_false",
                max_attempts=max_attempts,
            )
            if ok:
                sent += 1
            else:
                failed += 1
        except Exception as exc:
            mark_security_notice_result(
                conn,
                event_id=item["event_id"],
                delivered=False,
                error=type(exc).__name__,
                max_attempts=max_attempts,
            )
            failed += 1
    return sent, failed


def rotate_security_epoch_and_revoke_in_tx(
    conn: sqlite3.Connection,
    user_id: str,
) -> int | None:
    """Advance security & passkey epochs and revoke refresh tokens inside an open transaction.

    Must be invoked inside an already-open ``BEGIN IMMEDIATE`` transaction on the
    shared ``auth.db`` SQLite database so factor mutations (MFA enable/disable,
    recovery regeneration, passkey removal, logout-all) cannot commit independently
    of token revocation.
    """
    new_epoch: int | None = None
    if _table_exists(conn, "users"):
        cur = conn.execute(
            "UPDATE users SET security_epoch = security_epoch + 1 WHERE id = ?",
            (user_id,),
        )
        if cur.rowcount > 0:
            rotate_passkey_security_epoch(conn, user_id)
            row = conn.execute(
                "SELECT security_epoch FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
            new_epoch = int(row["security_epoch"]) if row is not None else 0
        else:
            new_epoch = 0
    if _table_exists(conn, "refresh_tokens"):
        conn.execute(
            "UPDATE refresh_tokens SET revoked = 1 WHERE user_id = ? AND revoked = 0",
            (user_id,),
        )
    return new_epoch
