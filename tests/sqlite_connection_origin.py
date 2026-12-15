# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Where a test-run SQLite connection was opened
"""Name, in its ``repr``, the code that opened each SQLite connection of a test run.

Python reports a connection that is garbage collected while open as an ``unclosed
database`` warning in whichever test happens to be running, often long after and far
from the code that leaked it. Connections opened through :func:`sqlite3.connect`, or
through ``sqlite3.dbapi2.connect`` as SQLAlchemy's SQLite dialect calls it, during the
run are made instances of :class:`OriginConnection`, which records the
nearest project frames at open time and shows them in its ``repr``; the warning and
pytest's report of it print that ``repr``, so they name the leaking call site.

A caller that passes its own ``factory``, or any argument after the database
positionally (deprecated since CPython 3.14), gets the call unchanged. Recording
walks at most a few dozen frames and stores one short string, a few microseconds
per connection.
"""

from __future__ import annotations

import functools
import sqlite3
import sqlite3.dbapi2
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

#: Path fragments that mark a project frame worth naming.
_PROJECT_MARKERS = ("/src/fluctara/", "/tests/")

#: Project frames named per connection, innermost first.
_FRAMES_NAMED = 4

#: Frames walked before giving up on finding project frames; library stacks such as a
#: SQLAlchemy pool checkout run well past forty frames before reaching project code.
_FRAMES_WALKED = 400

#: Frames named, innermost first, when no project frame opened the connection.
_FOREIGN_FRAMES_NAMED = 3

_THIS_FILE = str(Path(__file__).resolve())


def _origin(frame: Any) -> str:
    """Return the nearest project frames above ``frame`` as ``path:line`` joined by ``<``.

    Without any project frame, name the innermost foreign frames and the thread instead,
    so a connection a library or a worker thread opened still says where it came from.
    """
    named: list[str] = []
    foreign: list[str] = []
    walked = 0
    while frame is not None and walked < _FRAMES_WALKED and len(named) < _FRAMES_NAMED:
        filename = frame.f_code.co_filename
        if filename != _THIS_FILE and len(foreign) < _FOREIGN_FRAMES_NAMED:
            foreign.append(f"{Path(filename).name}:{frame.f_lineno}")
        if filename != _THIS_FILE:
            for marker in _PROJECT_MARKERS:
                index = filename.rfind(marker)
                if index >= 0:
                    named.append(f"{filename[index + 1 :]}:{frame.f_lineno}")
                    break
        frame = frame.f_back
        walked += 1
    if named:
        return " < ".join(named)
    thread = threading.current_thread().name
    return f"outside the project in thread {thread} ({' < '.join(foreign)})"


class OriginConnection(sqlite3.Connection):
    """A :class:`sqlite3.Connection` whose ``repr`` names the code that opened it."""

    origin: str = "unrecorded"

    def __repr__(self) -> str:
        """Return the standard ``sqlite3.Connection`` representation and the open site.

        The text keeps the standard ``<sqlite3.Connection object at 0x...`` prefix:
        pytest-cov recognises the unclosed-database warnings coverage itself causes by
        that prefix, and a different class name in it would turn them into errors.
        """
        return f"<sqlite3.Connection object at {id(self):#x} opened at {self.origin}>"


def connect_recording_origin(
    connect: Callable[..., sqlite3.Connection],
) -> Callable[..., sqlite3.Connection]:
    """Wrap ``connect`` so each connection it opens records where it was opened.

    Parameters
    ----------
    connect
        The original :func:`sqlite3.connect`.

    Returns
    -------
    Callable[..., sqlite3.Connection]
        A drop-in ``connect`` that opens :class:`OriginConnection` instances unless the
        caller names another ``factory`` or passes more than the database positionally.
    """

    @functools.wraps(connect)
    def recording(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        """Open the connection through ``connect`` and stamp its origin."""
        if "factory" in kwargs or len(args) > 1:
            return connect(*args, **kwargs)
        connection = connect(*args, factory=OriginConnection, **kwargs)
        if isinstance(connection, OriginConnection):
            connection.origin = _origin(sys._getframe(1))
        return connection

    return recording


def install(patch: pytest.MonkeyPatch) -> None:
    """Replace ``connect`` of :mod:`sqlite3` and of ``sqlite3.dbapi2`` through ``patch``.

    Both names are bound to the same function at import, and SQLAlchemy's SQLite
    dialect reaches it through ``sqlite3.dbapi2``. Installing twice keeps one wrapper.
    """
    if getattr(sqlite3.connect, "__wrapped__", None) is None:
        recording = connect_recording_origin(sqlite3.connect)
        patch.setattr(sqlite3, "connect", recording)
        patch.setattr(sqlite3.dbapi2, "connect", recording)
