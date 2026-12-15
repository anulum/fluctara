# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — A leaked test connection names where it was opened
"""Every SQLite connection of the run records its open site, and a leak report shows it."""

from __future__ import annotations

import gc
import sqlite3
import sqlite3.dbapi2
import threading
import warnings

import pytest
from sqlalchemy import create_engine

from tests.sqlite_connection_origin import OriginConnection, connect_recording_origin, install


class _CallerFactory(sqlite3.Connection):
    """A factory a caller chose itself."""


def _open_and_drop() -> None:
    """Open a connection and lose it without closing it."""
    sqlite3.connect(":memory:")


def test_the_run_opens_connections_that_name_their_open_site() -> None:
    """The suite's ``sqlite3.connect`` stamps the test line that opened the connection."""
    connection = sqlite3.connect(":memory:")
    try:
        assert isinstance(connection, OriginConnection)
        assert connection.origin.startswith("tests/unit/test_sqlite_connection_origin.py:")
        assert repr(connection) == (
            f"<sqlite3.Connection object at {id(connection):#x} opened at {connection.origin}>"
        )
    finally:
        connection.close()


def test_an_unclosed_connection_report_names_the_leaking_call() -> None:
    """The ``unclosed database`` warning carries the frames that opened the connection."""
    # Garbage an earlier test left is collected first and reported as usual, so only the
    # connection opened here is counted.
    gc.collect()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always", ResourceWarning)
        _open_and_drop()
        gc.collect()
    messages = [str(item.message) for item in caught if item.category is ResourceWarning]
    assert len(messages) == 1
    assert "unclosed database" in messages[0]
    assert "opened at tests/unit/test_sqlite_connection_origin.py:" in messages[0]
    assert " < tests/unit/test_sqlite_connection_origin.py:" in messages[0]


def test_a_caller_factory_is_kept() -> None:
    """A connection class the caller names is not replaced."""
    connection = sqlite3.connect(":memory:", factory=_CallerFactory)
    try:
        assert type(connection) is _CallerFactory
    finally:
        connection.close()


def test_generated_code_is_skipped_for_the_nearest_project_frame() -> None:
    """A frame outside the project is passed over; the nearest project frame is named."""
    connect = connect_recording_origin(sqlite3.connect)
    opened = eval("connect(':memory:')", {"connect": connect})
    try:
        assert opened.origin.startswith("tests/unit/test_sqlite_connection_origin.py:")
    finally:
        opened.close()
    assert OriginConnection.origin == "unrecorded"


def test_a_connection_with_no_project_frame_names_its_thread_and_library_frames() -> None:
    """Opened in a thread with no project frame, the origin names the thread and its frames."""
    found: list[str] = []
    library = compile(
        "def target():\n"
        "    opened = connect(':memory:')\n"
        "    found.append(opened.origin)\n"
        "    opened.close()\n",
        "/usr/lib/python3/library.py",
        "exec",
    )
    namespace: dict[str, object] = {
        "connect": connect_recording_origin(sqlite3.connect),
        "found": found,
    }
    exec(library, namespace)
    target = namespace["target"]
    assert callable(target)
    worker = threading.Thread(target=target, name="pool-worker")
    worker.start()
    worker.join()
    assert len(found) == 1
    assert found[0].startswith("outside the project in thread pool-worker (library.py:2 < ")
    assert "threading.py:" in found[0]


def test_an_sqlalchemy_connection_names_its_open_site() -> None:
    """SQLAlchemy's SQLite dialect connects through ``sqlite3.dbapi2``, which is covered."""
    assert sqlite3.dbapi2.connect is sqlite3.connect
    engine = create_engine("sqlite://")
    try:
        with engine.connect() as connection:
            dbapi = connection.connection.dbapi_connection
            assert isinstance(dbapi, OriginConnection)
            assert dbapi.origin.startswith("tests/unit/test_sqlite_connection_origin.py:")
    finally:
        engine.dispose()


def test_installing_twice_keeps_one_wrapper(monkeypatch: pytest.MonkeyPatch) -> None:
    """A second install leaves the installed wrapper in place."""
    installed = sqlite3.connect
    install(monkeypatch)
    assert sqlite3.connect is installed
    assert getattr(sqlite3.connect, "__wrapped__", None) is not None
