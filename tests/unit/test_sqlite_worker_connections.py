# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Worker-thread SQLite connection tests
"""Tests that the account stores retire each worker thread's SQLite connection."""

from __future__ import annotations

import gc
import sqlite3
import subprocess
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from fluctara.platform.auth_audit_store import AuthAuditStore
from fluctara.platform.email_verification_store import EmailVerificationStore
from fluctara.platform.login_guard import LoginGuard
from fluctara.platform.mfa_attempt_guard import MFAAttemptGuard
from fluctara.platform.mfa_store import MFAStore
from fluctara.platform.passkey_store import PasskeyStore
from fluctara.platform.refresh_store import RefreshTokenStore
from fluctara.platform.sqlite_paths import adopt_thread_connection, release_thread_connection
from fluctara.platform.store import UserStore


class _TrackedConnection(sqlite3.Connection):
    """A connection that records its close, readable from any thread."""

    closed = False

    def close(self) -> None:
        super().close()
        self.closed = True


class _Owner:
    """Stands in for the store that holds the thread-local state."""


@pytest.fixture
def tracked(monkeypatch: pytest.MonkeyPatch) -> None:
    """Open every SQLite connection as a :class:`_TrackedConnection`."""
    connect = sqlite3.connect

    def _connect(*arguments: Any, **options: Any) -> sqlite3.Connection:
        options.setdefault("factory", _TrackedConnection)
        connection: sqlite3.Connection = connect(*arguments, **options)
        return connection

    monkeypatch.setattr(sqlite3, "connect", _connect)


def _thread_connection(store: Any) -> _TrackedConnection:
    getter = getattr(store, "_get_conn", None) or store._conn
    connection = getter()
    assert isinstance(connection, _TrackedConnection)
    return connection


_FILE_STORES: tuple[Callable[[Path], Any], ...] = (
    UserStore,
    RefreshTokenStore,
    MFAStore,
    EmailVerificationStore,
    PasskeyStore,
    LoginGuard,
    MFAAttemptGuard,
)


@pytest.mark.usefixtures("tracked")
@pytest.mark.parametrize("build", _FILE_STORES, ids=lambda build: build.__name__)
def test_a_worker_threads_connection_is_closed_when_the_worker_exits(
    build: Callable[[Path], Any], tmp_path: Path
) -> None:
    """A request worker never calls ``close()``; its connection must not outlive it open."""
    store = build(tmp_path / "auth.db")
    opened: list[_TrackedConnection] = []
    worker = threading.Thread(target=lambda: opened.append(_thread_connection(store)))
    worker.start()
    worker.join()
    assert len(opened) == 1
    assert opened[0].closed
    assert not _thread_connection(store).closed
    store.close()


@pytest.mark.usefixtures("tracked")
@pytest.mark.parametrize("build", _FILE_STORES, ids=lambda build: build.__name__)
def test_close_releases_the_calling_threads_connection(
    build: Callable[[Path], Any], tmp_path: Path
) -> None:
    """``close()`` closes the caller's connection, and the store reopens one on next use."""
    store = build(tmp_path / "auth.db")
    first = _thread_connection(store)
    store.close()
    assert first.closed
    second = _thread_connection(store)
    assert second is not first
    assert not second.closed
    store.close()


@pytest.mark.usefixtures("tracked")
@pytest.mark.parametrize("build", (LoginGuard, MFAAttemptGuard), ids=lambda build: build.__name__)
def test_a_guard_closes_its_shared_in_memory_connection(build: Callable[[], Any]) -> None:
    """An in-memory guard has one shared connection, and ``close()`` closes it."""
    guard = build()
    shared = _thread_connection(guard)
    guard.close()
    assert shared.closed


@pytest.mark.usefixtures("tracked")
def test_the_audit_store_closes_its_shared_in_memory_connection(tmp_path: Path) -> None:
    """A file-backed audit store holds nothing open; an in-memory one holds one connection."""
    key = b"k" * 32
    memory = AuthAuditStore(":memory:", key)
    shared = memory._shared
    assert isinstance(shared, _TrackedConnection)
    memory.close()
    assert shared.closed
    on_disk = AuthAuditStore(tmp_path / "audit.db", key)
    assert on_disk._shared is None
    on_disk.close()


def test_a_main_thread_connection_is_closed_by_an_explicit_release() -> None:
    """A release closes the connection, cancels the pending close and may be repeated."""
    owner = _Owner()
    local = threading.local()
    connection = sqlite3.connect(":memory:")
    adopt_thread_connection(local, connection, owner)
    assert local.conn is connection
    release = local.release
    assert release.alive
    assert release.atexit is False
    release_thread_connection(local)
    assert local.conn is None
    assert not release.alive
    with pytest.raises(sqlite3.ProgrammingError):
        connection.execute("SELECT 1")
    release_thread_connection(local)


def test_a_connection_that_was_never_adopted_is_closed_by_a_release_too() -> None:
    """State that holds only a connection, without a pending close, is still released."""
    local = threading.local()
    connection = sqlite3.connect(":memory:")
    local.conn = connection
    release_thread_connection(local)
    assert (local.conn, local.release) == (None, None)
    with pytest.raises(sqlite3.ProgrammingError):
        connection.execute("SELECT 1")


@pytest.mark.usefixtures("tracked")
@pytest.mark.parametrize("build", _FILE_STORES, ids=lambda build: build.__name__)
def test_a_store_dropped_in_the_main_thread_closes_its_connection(
    build: Callable[[Path], Any], tmp_path: Path
) -> None:
    """A store built and dropped by one thread, as a test or a script does, leaves nothing open."""
    store = build(tmp_path / "auth.db")
    connection = _thread_connection(store)
    del store
    gc.collect()
    assert connection.closed


@pytest.mark.usefixtures("tracked")
@pytest.mark.parametrize("build", _FILE_STORES, ids=lambda build: build.__name__)
def test_a_store_dropped_by_another_thread_closes_the_first_threads_connection(
    build: Callable[[Path], Any], tmp_path: Path
) -> None:
    """The thread that drops a store need not be the one that opened its connection."""
    held = [build(tmp_path / "auth.db")]
    connection = _thread_connection(held[0])

    def _drop() -> None:
        held.clear()
        gc.collect()

    worker = threading.Thread(target=_drop)
    worker.start()
    worker.join()
    assert connection.closed


def test_a_thread_bound_connection_is_left_alone_by_another_threads_collector() -> None:
    """A connection that refuses other threads is not closed, and no error escapes."""
    owner = _Owner()
    local = threading.local()
    connection = sqlite3.connect(":memory:")
    adopt_thread_connection(local, connection, owner)
    release = local.release
    worker = threading.Thread(target=release)
    worker.start()
    worker.join()
    assert not release.alive
    assert connection.execute("SELECT 1").fetchone() == (1,)
    connection.close()


def test_an_explicit_release_in_a_worker_cancels_the_pending_one() -> None:
    """After ``close()`` in a worker, the worker's exit has nothing left to close."""
    owner = _Owner()
    local = threading.local()
    seen: list[tuple[bool, bool]] = []

    def _work() -> None:
        adopt_thread_connection(local, sqlite3.connect(":memory:"), owner)
        release = local.release
        pending = bool(release.alive)
        release_thread_connection(local)
        seen.append((pending, bool(release.alive)))

    worker = threading.Thread(target=_work)
    worker.start()
    worker.join()
    assert seen == [(True, False)]


_CHURN = """
import gc, sys, threading
from fluctara.platform.login_guard import LoginGuard
from fluctara.platform.store import UserStore

path, rounds = sys.argv[1], int(sys.argv[2])
stop = False


def churn():
    while not stop:
        store, guard = UserStore(path), LoginGuard(path)
        store._get_conn().execute("SELECT 1")
        guard.retry_after("a@example.test")
        def use():
            store._get_conn().execute("SELECT 1")
            guard.retry_after("b@example.test")

        worker = threading.Thread(target=use)
        worker.start()
        worker.join()
        del store, guard


threads = [threading.Thread(target=churn) for _ in range(3)]
for thread in threads:
    thread.start()
for index in range(rounds):
    store, guard = UserStore(path), LoginGuard(path)
    store._get_conn().execute("SELECT 1")
    guard.retry_after("a@example.test")
    del store, guard
    if index % 50 == 0:
        gc.collect()
stop = True
for thread in threads:
    thread.join()
print("done")
"""


def test_stores_created_and_dropped_across_threads_do_not_crash_the_interpreter(
    tmp_path: Path,
) -> None:
    """Main-thread stores are built and dropped while other threads do the same.

    A pending close attached to the stores' ``threading.local`` object ended this workload
    with a segmentation fault. It runs in a child process, so a crash is a failed
    assertion here and does not take the test run with it.
    """
    result = subprocess.run(
        [sys.executable, "-X", "faulthandler", "-c", _CHURN, str(tmp_path / "auth.db"), "1500"],
        capture_output=True,
        text=True,
        timeout=240,
        check=False,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    assert result.stdout.strip() == "done"
