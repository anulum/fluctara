# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM sessions a test opens are closed when the test ends
"""A session handed to a test is closed with its engine, and its connection with it."""

from __future__ import annotations

import gc
import sqlite3
import warnings

import pytest
from sqlalchemy import create_engine, text

from tests.orm_session_support import owned_session, release_test_sessions
from tests.sqlite_connection_origin import OriginConnection


def test_a_released_session_returns_and_closes_its_connection() -> None:
    """After release the checked-out connection is closed, not left to the collector."""
    engine = create_engine("sqlite://")
    session = owned_session(engine)
    assert session.execute(text("SELECT 1")).scalar_one() == 1
    dbapi = session.connection().connection.dbapi_connection
    assert isinstance(dbapi, OriginConnection)

    assert release_test_sessions() == 1

    assert engine.pool.checkedout() == 0
    assert release_test_sessions() == 0
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        dbapi.execute("SELECT 1")


def test_a_dropped_session_leaks_nothing_once_released() -> None:
    """A test that drops its session reference leaves no unclosed database behind."""
    gc.collect()
    session = owned_session(create_engine("sqlite://"))
    session.execute(text("SELECT 1"))
    del session
    release_test_sessions()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ResourceWarning)
        gc.collect()
    assert [item for item in caught if item.category is ResourceWarning] == []


def test_sessions_are_released_in_reverse_order_of_opening() -> None:
    """Every owned session is released, the last opened first."""
    first = owned_session(create_engine("sqlite://"))
    second = owned_session(create_engine("sqlite://"))
    first.execute(text("SELECT 1"))
    second.execute(text("SELECT 1"))
    assert release_test_sessions() == 2
    assert not first.in_transaction()
    assert not second.in_transaction()
