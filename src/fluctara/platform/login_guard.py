# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Login attempt guard (per-account lockout)
"""Per-account brute-force lockout.

The per-IP rate limiter does not stop an attacker who spreads guesses for one
account across many IPs. This tracks consecutive failed logins per email and, once
a threshold is crossed, locks that account for a cooldown (which lengthens with
repeated lockouts). A successful login clears the record. The lock is reported with
a generic message + Retry-After so it neither aids account enumeration nor leaks the
remaining time beyond what the client needs.

An attempt is counted before its password is checked (:meth:`LoginGuard.claim`), and
the lock is read and the attempt written in one transaction. Attempts that arrive
together therefore share one limit, and none of them can end a lock that is running.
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

# After this many consecutive failures the account locks.
MAX_FAILURES = 5
# Base cooldown, doubled on each subsequent lock-out (capped).
BASE_LOCKOUT_S = 900  # 15 minutes
MAX_LOCKOUT_S = 24 * 3600  # 24 hours

_CREATE_ATTEMPTS = """
CREATE TABLE IF NOT EXISTS login_attempts (
    email TEXT PRIMARY KEY,
    failures INTEGER NOT NULL DEFAULT 0,
    lockouts INTEGER NOT NULL DEFAULT 0,
    locked_until REAL NOT NULL DEFAULT 0
)
"""


def _now() -> float:
    return datetime.now(UTC).timestamp()


def _seconds_left(locked_until: float) -> int:
    remaining = locked_until - _now()
    return int(remaining) + 1 if remaining > 0 else 0


class LoginGuard:
    """SQLite-backed per-account failed-login tracker (shares the auth database)."""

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
            self._shared.execute(_CREATE_ATTEMPTS)
            self._shared.commit()
        else:
            self._local = threading.local()
            ensure_sqlite_parent(self._db_path)
            conn = self._conn()
            conn.execute(_CREATE_ATTEMPTS)
            conn.commit()

    def _conn(self) -> sqlite3.Connection:
        if self._in_memory:
            return self._shared
        conn = getattr(getattr(self, "_local", None), "conn", None)
        if conn is None:
            conn = sqlite3.connect(self._db_path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute(_CREATE_ATTEMPTS)
            conn.commit()
            adopt_thread_connection(self._local, conn, self)
        return conn

    def close(self) -> None:
        """Close the shared in-memory connection, or this thread's connection to the file."""
        if self._in_memory:
            self._shared.close()
            return
        release_thread_connection(self._local)

    def retry_after(self, email: str) -> int:
        """Seconds until `email` may try again, or 0 if it is not locked."""
        row = (
            self._conn()
            .execute("SELECT locked_until FROM login_attempts WHERE email = ?", (email,))
            .fetchone()
        )
        return 0 if row is None else _seconds_left(row["locked_until"])

    def _count(self, email: str) -> tuple[int, int]:
        """Count one attempt unless `email` is locked; return the wait before and after it."""
        conn = self._conn()
        with self._counting, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT failures, lockouts, locked_until FROM login_attempts WHERE email = ?",
                (email,),
            ).fetchone()
            wait = _seconds_left(row["locked_until"]) if row else 0
            if wait:
                return wait, wait
            failures = (row["failures"] if row else 0) + 1
            lockouts = row["lockouts"] if row else 0
            locked_until = 0.0
            if failures >= MAX_FAILURES:
                lockouts += 1
                wait = min(BASE_LOCKOUT_S * (2 ** (lockouts - 1)), MAX_LOCKOUT_S)
                locked_until = _now() + wait
                failures = 0  # reset the streak; the lock is now what gates entry
            conn.execute(
                "INSERT INTO login_attempts (email, failures, lockouts, locked_until) "
                "VALUES (?, ?, ?, ?) ON CONFLICT(email) DO UPDATE SET "
                "failures = excluded.failures, lockouts = excluded.lockouts, "
                "locked_until = excluded.locked_until",
                (email, failures, lockouts, locked_until),
            )
        return 0, wait

    def claim(self, email: str) -> int:
        """Count an attempt before its password is checked, and say whether it may go ahead.

        Returns 0 when it may, otherwise the Retry-After in seconds. A refused attempt
        changes nothing. After a right password, :meth:`record_success` clears the count;
        after a wrong one, :meth:`retry_after` tells whether this attempt was the last.
        """
        return self._count(email)[0]

    def record_failure(self, email: str) -> int:
        """Register a failed attempt; lock the account if the threshold is hit.

        For a proof that cannot be guessed, such as a passkey assertion; an attempt that
        passed :meth:`claim` is counted already. Returns the Retry-After in seconds of the
        lock that this failure set or found (0 if not locked).
        """
        return self._count(email)[1]

    def record_success(self, email: str) -> None:
        """Clear the record after a successful login."""
        conn = self._conn()
        with self._counting, conn:
            conn.execute("DELETE FROM login_attempts WHERE email = ?", (email,))
