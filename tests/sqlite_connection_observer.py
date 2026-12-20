# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Real SQLite connection custody observations
"""Observe actual SQLite handles without replacing connections or reading store internals."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator, Sequence
from contextlib import ExitStack, contextmanager
from typing import ParamSpec

import pytest
from sqlalchemy import Connection, Engine, event

P = ParamSpec("P")


@contextmanager
def observe_connections(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[sqlite3.Connection]]:
    """Retain actual connect results and release all handles even when an assertion fails."""
    connections: list[sqlite3.Connection] = []

    def observe(connect: Callable[P, sqlite3.Connection]) -> Callable[P, sqlite3.Connection]:
        """Preserve the provider signature and return the actual newly opened connection."""

        def tracked(*args: P.args, **kwargs: P.kwargs) -> sqlite3.Connection:
            """Record the actual handle without intercepting queries, transactions or close."""
            connection = connect(*args, **kwargs)
            connections.append(connection)
            return connection

        return tracked

    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, "connect", observe(sqlite3.connect))
        try:
            yield connections
        finally:
            for connection in connections:
                connection.close()


def assert_connections_closed(connections: Sequence[sqlite3.Connection]) -> None:
    """Require every observed real handle to reject SQL because the database was closed."""
    assert connections
    for connection in connections:
        with pytest.raises(sqlite3.ProgrammingError, match="closed database"):
            connection.execute("SELECT 1")


@contextmanager
def assert_failed_engine_disposed(observer: Engine) -> Iterator[None]:
    """Require failed SQLite startup to dispose the new engine and close its handles.

    Keep the candidate alive through both assertions. Otherwise the test suite's
    engine finalizer could close a leaked pool before we observe it. The existing
    observer stays open to verify rollback and a later retry against the same file.
    """
    candidates: set[Engine] = set()
    disposed: set[Engine] = set()
    handles: list[sqlite3.Connection] = []

    def observe(connection: Connection) -> None:
        """Capture real driver connections only for the database under test."""
        candidate = connection.engine
        if candidate is observer or candidate.url != observer.url:
            return
        candidates.add(candidate)
        handle = connection.connection.dbapi_connection
        assert isinstance(handle, sqlite3.Connection)
        handles.append(handle)

    def record_disposal(engine: Engine) -> None:
        """Count disposal only for an engine seen opening this database."""
        if engine in candidates:
            disposed.add(engine)

    with ExitStack() as listeners:
        event.listen(Engine, "engine_connect", observe)
        listeners.callback(event.remove, Engine, "engine_connect", observe)
        event.listen(Engine, "engine_disposed", record_disposal)
        listeners.callback(event.remove, Engine, "engine_disposed", record_disposal)
        try:
            yield
            assert_connections_closed(handles)
            assert candidates == disposed
        finally:
            for candidate in candidates - disposed:
                candidate.dispose()
