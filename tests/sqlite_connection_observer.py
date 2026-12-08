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
from contextlib import contextmanager
from typing import ParamSpec

import pytest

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
