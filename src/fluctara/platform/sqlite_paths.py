# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SQLite path helpers
"""Filesystem and WAL-bootstrap helpers for SQLite-backed platform stores."""

from __future__ import annotations

import contextlib
import os
import sqlite3
import threading
import time
import weakref
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path

_WAL_INIT_RETRIES = 25


class _WorkerLifetime:
    """A weak-reference target owned only by the current worker thread."""


class _Workers(threading.local):
    """Keep a worker's lifetime independent of stores released by other threads."""

    def __init__(self) -> None:
        """Create one lifetime per thread, shared by the connections it opened."""
        self.lifetime = _WorkerLifetime()


_workers = _Workers()


def _close_from_its_thread(connection: sqlite3.Connection) -> None:
    """Close ``connection`` unless it is bound to another thread than the caller's.

    A connection opened without ``check_same_thread=False`` refuses to be closed from any
    other thread. A collector running elsewhere then leaves it as it found it.
    """
    with contextlib.suppress(sqlite3.ProgrammingError):
        connection.close()


def adopt_thread_connection(
    local: threading.local, connection: sqlite3.Connection, owner: object
) -> None:
    """Publish ``connection`` as this thread's handle in ``local`` and retire it with the thread.

    Request workers outlive individual sockets and end without telling the stores. A
    connection opened in a worker is closed when that worker exits. One opened in the main
    thread is closed when ``owner``, the store, is dropped. Neither is closed during
    interpreter shutdown, and :func:`release_thread_connection` closes either at once.

    The pending close is never attached to ``local`` itself. Under concurrent creation and
    dropping of stores, a weak-reference callback on the ``threading.local`` object ended
    the interpreter with a segmentation fault on CPython 3.12 and 3.13.

    Parameters
    ----------
    local : threading.local
        The store's thread-local state. It gains ``conn`` and ``release``.
    connection : sqlite3.Connection
        The connection this thread opened and configured. Only this thread uses it, but the
        store may be dropped by another one, so it is opened with
        ``check_same_thread=False`` to let that thread close it.
    owner : object
        The store that holds ``local``. It outlives every use of the connection.
    """
    in_main_thread = threading.current_thread() is threading.main_thread()
    lifetime: object = owner if in_main_thread else _workers.lifetime
    release = weakref.finalize(lifetime, _close_from_its_thread, connection)
    release.atexit = False
    local.release = release
    local.conn = connection


def close_with_owner(owner: object, connection: sqlite3.Connection) -> None:
    """Close ``connection`` when ``owner`` is collected without having been closed.

    For a store that holds one connection for its whole life and shares it between threads
    (``check_same_thread=False``). An explicit ``close()`` remains the normal path. A store
    that is dropped instead closes its connection at its own end, so the handle is not left
    for the collector to find.

    Parameters
    ----------
    owner : object
        The store that opened the connection.
    connection : sqlite3.Connection
        The connection the store holds. One bound to its opening thread is closed only
        when the store is collected in that thread.
    """
    weakref.finalize(owner, _close_from_its_thread, connection)


def release_thread_connection(local: threading.local) -> None:
    """Close the connection this thread holds in ``local`` and cancel its pending release."""
    connection = getattr(local, "conn", None)
    if connection is None:
        return
    connection.close()
    release = getattr(local, "release", None)
    if release is not None:
        release.detach()
    local.release = None
    local.conn = None


class SchemaCheck:
    """Run a store's schema check once for each state of its database file.

    The check writes. A worker thread that repeats it on its first use waits for every
    other writer and fails after the busy timeout, although it only wants to read. The
    check runs again when the file was replaced or another connection changed its schema.
    """

    def __init__(self, db_path: str | Path) -> None:
        """Watch the file at ``db_path``."""
        self._db_path = db_path
        self._checked: tuple[int, int, int] | None = None

    def _state(self, connection: sqlite3.Connection) -> tuple[int, int, int]:
        """Return the identity of the file and the counter of its schema changes."""
        # The first statement creates a missing file, so it comes before the look at it.
        version = connection.execute("PRAGMA schema_version").fetchone()[0]
        file = os.stat(self._db_path)
        return file.st_dev, file.st_ino, int(version)

    def run(
        self, connection: sqlite3.Connection, ensure: Callable[[sqlite3.Connection], None]
    ) -> None:
        """Call ``ensure`` unless it has already succeeded on this state of the file.

        Parameters
        ----------
        connection : sqlite3.Connection
            The open connection of the calling thread, outside a transaction.
        ensure : Callable[[sqlite3.Connection], None]
            Idempotent check that creates or migrates the schema and commits it.
        """
        if self._state(connection) != self._checked:
            ensure(connection)
            self._checked = self._state(connection)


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
    db_path : str | Path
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
    conn : sqlite3.Connection
        Open SQLite connection to configure.
    busy_timeout_ms : int
        Milliseconds SQLite waits on normal lock contention.
    enable_foreign_keys : bool
        When ``True``, enables ``PRAGMA foreign_keys = ON``.
    synchronous_normal : bool
        When ``True``, sets ``PRAGMA synchronous = NORMAL`` (standard with WAL).
    ddl : Sequence[str]
        Optional sequence of idempotent DDL statements executed inside one
        ``BEGIN IMMEDIATE`` transaction.
    max_retries : int
        Maximum transient lock retry attempts (must be at least 1).

    Raises
    ------
    Exception
        Connection initialisation failed.
    sqlite3.OperationalError
        SQLite could not complete the requested journal setup.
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
