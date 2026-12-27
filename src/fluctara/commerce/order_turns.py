# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Turns of the workers that change one order
"""Let one worker at a time change an order, in every process that shares the database.

:func:`order_transaction` holds one transaction, in which an order is read and changed.
:func:`order_turn` holds work that commits several times, such as a message of the payment
provider that is stored first and applied afterwards. A worker can open transactions within
its turn, never a turn within a turn or within a transaction.

:func:`only_runner` chooses the one worker that does a job for all of them.

PostgreSQL gives an advisory lock for each. SQLite has one writer for the whole file, which is all
that a transaction needs. A turn cannot keep that writer over its commits, so it locks a file
beside the database. The kernel and the server release every lock when a process ends.
"""

from __future__ import annotations

import fcntl
import hashlib
import os
import threading
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path

from sqlalchemy import Connection, Engine, create_engine, text
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

# First keys of the advisory locks. No other module uses these numbers.
_TRANSACTION_NAMESPACE = 5526095
_TURN_NAMESPACE = 5526096
_JOB_NAMESPACE = 5526097
_ADVISORY_LOCK = text("SELECT pg_advisory_xact_lock(:namespace, hashtext(:identity))")
_TRY_ADVISORY_LOCK = text("SELECT pg_try_advisory_xact_lock(:namespace, hashtext(:identity))")

# Fixed stripes bound the number of lock files and keep order names off the disk.
_STRIPES = 64
# Sessions on a database in memory belong to one process and can share one connection.
_MEMORY_TURNS = tuple(threading.Lock() for _ in range(_STRIPES))
# The writers of this process queue here, without the time limit that SQLite puts on a wait.
_SQLITE_WRITER = threading.RLock()


@contextmanager
def order_turn(db: Session, identity: str) -> Iterator[None]:
    """Hold the turn of one identity over several transactions of a session.

    What the session has read before is read again, because another worker may have changed it
    while this one waited.

    Parameters
    ----------
    db : Session
        Session of the caller. Its open transaction is committed before the wait.
    identity : str
        Order or checkout that the caller is about to change.

    Yields
    ------
    None
        The turn, which ends with the block or with the process.
    """
    db.commit()
    guard = _turn_guard(db, identity)
    # Nobody waits with a connection that the present holder may need.
    db.rollback()
    with guard:
        db.expire_all()
        yield


@contextmanager
def order_transaction(db: Session, identity: str) -> Iterator[None]:
    """Hold one transaction in which nobody else changes the same identity.

    The caller commits it. Without a commit everything is rolled back.

    Parameters
    ----------
    db : Session
        Session of the caller. Its open transaction is committed before the wait, and what it
        has read before is read again.
    identity : str
        Order that the caller is about to change.

    Yields
    ------
    None
        The transaction.
    """
    db.commit()
    db.expire_all()
    if db.get_bind().dialect.name == "sqlite":
        with _SQLITE_WRITER, _rolled_back(db):
            connection = db.connection()
            # Another session on the same connection in memory may have begun already.
            if not getattr(connection.connection.dbapi_connection, "in_transaction", False):
                connection.exec_driver_sql("BEGIN IMMEDIATE")
            yield
    else:
        with _rolled_back(db):
            _take_advisory_lock(db.connection(), _TRANSACTION_NAMESPACE, identity)
            yield


@contextmanager
def only_runner(db: Session, job: str) -> Iterator[bool]:
    """Try to become the one worker that does a job, without waiting for the present one.

    Parameters
    ----------
    db : Session
        Session on the database that the workers share.
    job : str
        Name of the job.

    Yields
    ------
    bool
        Whether the caller does the job now. It never does on a database in memory, which
        belongs to the requests of one process.
    """
    engine = db.get_bind().engine
    if engine.dialect.name == "sqlite":
        file = _database_file(db)
        db.rollback()
        if file is None:
            yield False
        else:
            with _file_lock(file.with_name(f"{file.name}.{job}.lock"), wait=False) as chosen:
                yield chosen
    else:
        with _own_connection(engine) as connection:
            names = {"namespace": _JOB_NAMESPACE, "identity": job}
            yield connection.scalar(_TRY_ADVISORY_LOCK, names) is True


@contextmanager
def _rolled_back(db: Session) -> Iterator[None]:
    """Roll back whatever the block has not committed."""
    try:
        yield
    finally:
        db.rollback()


def _turn_guard(db: Session, identity: str) -> AbstractContextManager[object]:
    """Choose the lock that every worker on this database shares."""
    engine = db.get_bind().engine
    if engine.dialect.name != "sqlite":
        return _advisory_turn(engine, identity)
    # The built-in hash differs between processes.
    stripe = hashlib.sha256(identity.encode()).digest()[0] % _STRIPES
    file = _database_file(db)
    if file is None:
        return _MEMORY_TURNS[stripe]
    return _file_lock(file.with_name(f"{file.name}.order-{stripe:02}.lock"), wait=True)


def _database_file(db: Session) -> Path | None:
    """Return the file of a SQLite database, or None when it lies in memory."""
    names = db.connection().exec_driver_sql("PRAGMA database_list")
    file = next(str(path) for _number, name, path in names if name == "main")
    return Path(file) if file else None


@contextmanager
def _file_lock(path: Path, *, wait: bool) -> Iterator[bool]:
    """Lock a file beside a SQLite database and tell whether this worker holds it.

    The database file itself is never opened here: closing it would release SQLite's locks.
    """
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        held = True
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            held = False
        yield held
    finally:
        os.close(descriptor)


@contextmanager
def _own_connection(engine: Engine) -> Iterator[Connection]:
    """Open a connection beside the pool of the sessions.

    A lock that took its connection from the pool could leave none for the work it guards.
    """
    with create_engine(engine.url, poolclass=NullPool).connect() as connection:
        yield connection


@contextmanager
def _advisory_turn(engine: Engine, identity: str) -> Iterator[None]:
    """Hold an advisory lock on a connection of its own."""
    with _own_connection(engine) as connection:
        _take_advisory_lock(connection, _TURN_NAMESPACE, identity)
        yield


def _take_advisory_lock(connection: Connection, namespace: int, identity: str) -> None:
    """Wait for an advisory lock that lasts until the transaction of a connection ends."""
    connection.execute(_ADVISORY_LOCK, {"namespace": namespace, "identity": identity})
