# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Counting of guessed secrets
"""One count of attempts, and one lock, for every secret that somebody may guess.

The sign-in and the codes of the second factor keep their attempts in tables of their own
and count them the same way. An attempt is counted before its secret is checked, and the
lock is read and the attempt written in one transaction. Attempts that arrive together
therefore share one limit, and none of them can end a lock that is running.
"""

from __future__ import annotations

import sqlite3
import threading
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from fluctara.platform.sqlite_paths import (
    adopt_thread_connection,
    close_with_owner,
    ensure_sqlite_parent,
    release_thread_connection,
)

#: After this many attempts in a row without a success the key locks.
MAX_FAILURES = 5
#: Seconds of the first lock; each further one is twice as long.
BASE_LOCKOUT_S = 900
#: The longest lock, 24 hours.
MAX_LOCKOUT_S = 24 * 3600


@dataclass(frozen=True)
class AttemptTable:
    """The statements of one table of attempts.

    ``read``, ``write`` and ``clear`` take the columns of the key first, in the order in
    which the guard passes them; ``write`` then takes the failures, the locks so far and
    the end of the lock.
    """

    create: str
    read: str
    write: str
    clear: str


def _now() -> float:
    return datetime.now(UTC).timestamp()


def _seconds_left(locked_until: float) -> int:
    remaining = locked_until - _now()
    return int(remaining) + 1 if remaining > 0 else 0


class AttemptGuard:
    """Count attempts per key in one SQLite table, and lock a key that has too many."""

    def __init__(self, table: AttemptTable, db_path: str | Path = ":memory:") -> None:
        """Open the store at ``db_path`` (one shared connection for ``":memory:"``).

        Parameters
        ----------
        table : AttemptTable
            The statements of the table that holds the attempts.
        db_path : str or Path
            The database file, or ``":memory:"``.
        """
        self._table = table
        self._db_path = str(db_path)
        # Threads share the one connection of an in-memory store, and so its transaction.
        self._counting = threading.Lock()
        self._in_memory = self._db_path == ":memory:"
        if self._in_memory:
            self._shared = sqlite3.connect(":memory:", check_same_thread=False)
            close_with_owner(self, self._shared)
            self._prepare(self._shared)
        else:
            self._local = threading.local()
            ensure_sqlite_parent(self._db_path)
            self._conn()

    def _prepare(self, conn: sqlite3.Connection) -> None:
        conn.row_factory = sqlite3.Row
        conn.execute(self._table.create)
        conn.commit()

    def _conn(self) -> sqlite3.Connection:
        if self._in_memory:
            return self._shared
        conn: sqlite3.Connection | None = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self._db_path, check_same_thread=False)
            self._prepare(conn)
            adopt_thread_connection(self._local, conn, self)
        return conn

    def close(self) -> None:
        """Close the shared in-memory connection, or this thread's connection to the file."""
        if self._in_memory:
            self._shared.close()
            return
        release_thread_connection(self._local)

    def _wait(self, *key: str) -> int:
        """Return the seconds until ``key`` may try again, or 0 if it is not locked."""
        row = self._conn().execute(self._table.read, key).fetchone()
        return 0 if row is None else _seconds_left(row["locked_until"])

    def _count(self, *key: str) -> tuple[int, int]:
        """Count one attempt unless ``key`` is locked; return the wait before and after it."""
        conn = self._conn()
        with self._counting, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(self._table.read, key).fetchone()
            wait = _seconds_left(row["locked_until"]) if row else 0
            if wait:
                return wait, wait
            failures = (row["failures"] if row else 0) + 1
            lockouts = row["lockouts"] if row else 0
            locked_until = 0.0
            if failures >= MAX_FAILURES:
                lockouts += 1
                wait = min(BASE_LOCKOUT_S * 2 ** (lockouts - 1), MAX_LOCKOUT_S)
                locked_until = _now() + wait
                failures = 0  # reset the streak; the lock is now what gates entry
            conn.execute(self._table.write, (*key, failures, lockouts, locked_until))
        return 0, wait

    def _clear(self, *key: str) -> None:
        """Forget the attempts and the locks of ``key``."""
        conn = self._conn()
        with self._counting, conn:
            conn.execute(self._table.clear, key)
