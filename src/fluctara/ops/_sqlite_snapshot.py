# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Read one committed state across the SQLite backup sources
"""Hold a common read point for the source files of one backup."""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Iterable, Iterator
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path

_BUSY_ATTEMPTS = 3
# Divide the SQLite driver's normal five-second busy wait across attempts.
_BUSY_SECONDS = 5.0 / _BUSY_ATTEMPTS
# A commit between the two passes costs one attempt, a few milliseconds. The next pause of the
# writers lets one through, so sources are refused only after a minute without such a pause.
_CHANGE_SECONDS = 60.0
_PAUSE_SECONDS = 0.01


def _version(database: sqlite3.Connection) -> int:
    """Read a change counter meaningful only on this connection."""
    return int(next(database.execute("PRAGMA data_version"))[0])


def _acquire(sources: tuple[Path, ...], stack: ExitStack) -> dict[Path, sqlite3.Connection] | None:
    """Sample each connection twice, keeping the second read open on success."""
    readers: dict[Path, sqlite3.Connection] = {}
    versions: dict[Path, int] = {}
    for path in sources:
        reader = stack.enter_context(
            closing(
                sqlite3.connect(
                    path.as_uri() + "?mode=ro", uri=True, autocommit=True, timeout=_BUSY_SECONDS
                )
            )
        )
        readers[path] = reader
        versions[path] = _version(reader)
    # BEGIN is deferred. The second PRAGMA is the read that fixes the snapshot.
    for reader in readers.values():
        reader.execute("BEGIN")
    if any(_version(reader) != versions[path] for path, reader in readers.items()):
        return None
    return readers


@contextmanager
def read_snapshots(paths: Iterable[Path]) -> Iterator[dict[Path, sqlite3.Connection]]:
    """Pin one committed view of all distinct files before starting a copy.

    Compare each connection with itself. A match means that its snapshot
    still contains the revision seen on the first pass. All those intervals
    overlap between the end of the first pass and the first pinned read.
    Later WAL commits cannot advance a reader until its transaction ends.

    Parameters
    ----------
    paths : Iterable[Path]
        Resolved paths of the live databases, in manifest order.

    Yields
    ------
    dict[Path, sqlite3.Connection]
        Read-only connections held for this backup alone.

    Raises
    ------
    sqlite3.Error
        If a file cannot be read.
    sqlite3.OperationalError
        If a source stays locked for five seconds, or the sources keep changing
        between the passes for a minute.
    """
    sources = tuple(dict.fromkeys(paths))
    busy = 0
    deadline = time.monotonic() + _CHANGE_SECONDS
    while busy < _BUSY_ATTEMPTS and time.monotonic() < deadline:
        with ExitStack() as stack:
            try:
                readers = _acquire(sources, stack)
            except sqlite3.Error as exc:
                if exc.sqlite_errorcode != sqlite3.SQLITE_BUSY:
                    raise
                busy += 1
                continue
            if readers is not None:
                yield readers
                return
        time.sleep(_PAUSE_SECONDS)
    raise sqlite3.OperationalError("SQLite sources remained busy or changed between reads")
