# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — MFA attempt guard
"""SQLite-backed throttling for MFA code attempts.

A code is counted before it is checked (:meth:`MFAAttemptGuard.claim`), and the lock is
read and the attempt written in one transaction, so codes that arrive together share one
limit and none of them can end a lock that is running.
"""

from __future__ import annotations

import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path

from fluctara.platform.sqlite_paths import (
    adopt_thread_connection,
    close_with_owner,
    ensure_sqlite_parent,
    release_thread_connection,
)

MAX_FAILURES = 5
BASE_LOCKOUT_S = 900
MAX_LOCKOUT_S = 24 * 3600

_CREATE_MFA_ATTEMPTS = """
CREATE TABLE IF NOT EXISTS mfa_attempts (
    user_id TEXT NOT NULL,
    action TEXT NOT NULL,
    failures INTEGER NOT NULL DEFAULT 0,
    lockouts INTEGER NOT NULL DEFAULT 0,
    locked_until REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, action)
)
"""


def _now() -> float:
    return datetime.now(UTC).timestamp()


def _seconds_left(locked_until: float) -> int:
    remaining = locked_until - _now()
    return int(remaining) + 1 if remaining > 0 else 0


class MFAAttemptGuard:
    """Per-user, per-action MFA failed-code tracker."""

    def __init__(self, db_path: str | Path = ":memory:"):
        """Open the store at ``db_path`` (one shared connection for ``":memory:"``)."""
        self._db_path = str(db_path)
        # Threads share the one connection of an in-memory store, and so its transaction.
        self._counting = threading.Lock()
        self._in_memory = self._db_path == ":memory:"
        if self._in_memory:
            self._shared = sqlite3.connect(":memory:", check_same_thread=False)
            close_with_owner(self, self._shared)
            self._shared.row_factory = sqlite3.Row
            self._shared.execute(_CREATE_MFA_ATTEMPTS)
            self._shared.commit()
        else:
            self._local = threading.local()
            ensure_sqlite_parent(self._db_path)
            conn = self._conn()
            conn.execute(_CREATE_MFA_ATTEMPTS)
            conn.commit()

    def _conn(self) -> sqlite3.Connection:
        if self._in_memory:
            return self._shared
        conn = getattr(getattr(self, "_local", None), "conn", None)
        if conn is None:
            conn = sqlite3.connect(self._db_path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute(_CREATE_MFA_ATTEMPTS)
            conn.commit()
            adopt_thread_connection(self._local, conn, self)
        return conn

    def close(self) -> None:
        """Close the shared in-memory connection, or this thread's connection to the file."""
        if self._in_memory:
            self._shared.close()
            return
        release_thread_connection(self._local)

    def retry_after(self, user_id: str, action: str) -> int:
        """Return seconds until the MFA action may be retried, or 0."""
        row = (
            self._conn()
            .execute(
                "SELECT locked_until FROM mfa_attempts WHERE user_id = ? AND action = ?",
                (user_id, action),
            )
            .fetchone()
        )
        return 0 if row is None else _seconds_left(row["locked_until"])

    def claim(self, user_id: str, action: str) -> int:
        """Count a code before it is checked, and say whether it may be checked.

        Returns 0 when it may, otherwise the Retry-After in seconds. A refused code changes
        nothing. After a right code, :meth:`record_success` clears the count; after a wrong
        one, :meth:`retry_after` tells whether this attempt was the last.
        """
        conn = self._conn()
        with self._counting, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT failures, lockouts, locked_until FROM mfa_attempts "
                "WHERE user_id = ? AND action = ?",
                (user_id, action),
            ).fetchone()
            wait = _seconds_left(row["locked_until"]) if row else 0
            if wait:
                return wait
            failures = (row["failures"] if row else 0) + 1
            lockouts = row["lockouts"] if row else 0
            locked_until = 0.0
            if failures >= MAX_FAILURES:
                lockouts += 1
                locked_until = _now() + min(BASE_LOCKOUT_S * 2 ** (lockouts - 1), MAX_LOCKOUT_S)
                failures = 0
            conn.execute(
                """
                INSERT INTO mfa_attempts (user_id, action, failures, lockouts, locked_until)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(user_id, action) DO UPDATE SET
                    failures = excluded.failures,
                    lockouts = excluded.lockouts,
                    locked_until = excluded.locked_until
                """,
                (user_id, action, failures, lockouts, locked_until),
            )
        return 0

    def record_success(self, user_id: str, action: str) -> None:
        """Clear a user's failure record for a successful MFA action."""
        conn = self._conn()
        with self._counting, conn:
            conn.execute(
                "DELETE FROM mfa_attempts WHERE user_id = ? AND action = ?",
                (user_id, action),
            )
