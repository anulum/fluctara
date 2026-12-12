# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SQLite path helpers
"""Filesystem and WAL-bootstrap helpers for SQLite-backed platform stores."""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

_WAL_INIT_RETRIES = 25


@contextmanager
def sqlite_bootstrap(connection: sqlite3.Connection) -> Iterator[None]:
    """Close a newly opened handle if configuration or schema creation fails.

    Successful startup transfers ownership to the store. A SQLite connection's
    own context manager only ends the transaction and keeps the file open.
    """
    try:
        yield
    except BaseException:
        connection.close()
        raise


def ensure_sqlite_parent(db_path: str | Path) -> None:
    """Create the parent directory for a file-backed SQLite database.

    Parameters
    ----------
    db_path:
        SQLite database path. The in-memory sentinel ``":memory:"`` is ignored.
    """
    if str(db_path) == ":memory:":
        return
    Path(db_path).expanduser().parent.mkdir(parents=True, exist_ok=True)


def init_sqlite_wal(
    conn: sqlite3.Connection,
    *,
    busy_timeout_ms: int = 5000,
    enable_foreign_keys: bool = False,
    synchronous_normal: bool = False,
    ddl: Sequence[str] = (),
    max_retries: int = _WAL_INIT_RETRIES,
) -> None:
    """Configure WAL mode, busy timeout, and optional schema DDL safely across processes.

    When multiple worker processes open a fresh SQLite database simultaneously,
    SQLite may raise a transient ``OperationalError`` (``database is locked``)
    during the one-time journal-mode switch or initial schema transaction without
    invoking the busy handler. Retrying that bootstrap within a short bound lets
    all workers converge cleanly without failing startup.

    Parameters
    ----------
    conn:
        Open SQLite connection to configure.
    busy_timeout_ms:
        Milliseconds SQLite waits on normal lock contention.
    enable_foreign_keys:
        When ``True``, enables ``PRAGMA foreign_keys = ON``.
    synchronous_normal:
        When ``True``, sets ``PRAGMA synchronous = NORMAL`` (standard with WAL).
    ddl:
        Optional sequence of idempotent DDL statements executed inside one
        ``BEGIN IMMEDIATE`` transaction.
    max_retries:
        Maximum transient lock retry attempts (must be at least 1).
    """
    conn.execute(f"PRAGMA busy_timeout = {busy_timeout_ms}")
    if enable_foreign_keys:
        conn.execute("PRAGMA foreign_keys = ON")

    attempt = 0
    while True:
        try:
            mode = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
            if mode != "wal":
                conn.execute("PRAGMA journal_mode = WAL")
            if synchronous_normal:
                conn.execute("PRAGMA synchronous = NORMAL")
            if ddl:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    for statement in ddl:
                        conn.execute(statement)
                    conn.commit()
                except Exception:
                    conn.rollback()
                    raise
            return
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc).lower() or attempt + 1 >= max_retries:
                raise
            attempt += 1
            time.sleep(0.01 * min(attempt, 5))
