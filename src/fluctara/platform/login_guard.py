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


class LoginGuard:
    """SQLite-backed per-account failed-login tracker (shares the auth database)."""

    def __init__(self, db_path: str | Path = ":memory:"):
        """Open the store at ``db_path`` (one shared connection for ``":memory:"``)."""
        self._db_path = str(db_path)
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
        if row is None:
            return 0
        remaining = row["locked_until"] - _now()
        return int(remaining) + 1 if remaining > 0 else 0

    def record_failure(self, email: str) -> int:
        """Register a failed attempt; lock the account if the threshold is hit.

        Returns the lockout's Retry-After in seconds (0 if not yet locked).
        """
        conn = self._conn()
        row = conn.execute(
            "SELECT failures, lockouts FROM login_attempts WHERE email = ?", (email,)
        ).fetchone()
        failures = (row["failures"] if row else 0) + 1
        lockouts = row["lockouts"] if row else 0
        locked_until = 0.0
        retry = 0
        if failures >= MAX_FAILURES:
            lockouts += 1
            cooldown = min(BASE_LOCKOUT_S * (2 ** (lockouts - 1)), MAX_LOCKOUT_S)
            locked_until = _now() + cooldown
            retry = int(cooldown)
            failures = 0  # reset the streak; the lock is now what gates entry
        conn.execute(
            "INSERT INTO login_attempts (email, failures, lockouts, locked_until) "
            "VALUES (?, ?, ?, ?) ON CONFLICT(email) DO UPDATE SET "
            "failures = excluded.failures, lockouts = excluded.lockouts, "
            "locked_until = excluded.locked_until",
            (email, failures, lockouts, locked_until),
        )
        conn.commit()
        return retry

    def record_success(self, email: str) -> None:
        """Clear the record after a successful login."""
        conn = self._conn()
        conn.execute("DELETE FROM login_attempts WHERE email = ?", (email,))
        conn.commit()
