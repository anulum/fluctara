# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session Store Concurrency Tests
"""Thread-safety tests for the shared-connection SQLite session store.

A bare shared SQLite connection (``check_same_thread=False``) is not thread-safe;
without the store's lock these tests raise ``sqlite3.ProgrammingError`` or lose
writes under contention. They drive many worker threads through a barrier so the
operations genuinely overlap, then assert no row is lost and no error escapes.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path

import pytest

from fluctara.db.sessions import RecordingSample, SessionStore


def _run_concurrently(workers: int, work: Callable[[int], None]) -> list[BaseException]:
    """Run ``work(index)`` on ``workers`` threads released from one barrier."""
    barrier = threading.Barrier(workers)
    errors: list[BaseException] = []
    lock = threading.Lock()

    def runner(index: int) -> None:
        barrier.wait()
        try:
            work(index)
        except BaseException as exc:  # noqa: BLE001 - record any thread failure
            with lock:
                errors.append(exc)

    threads = [threading.Thread(target=runner, args=(i,)) for i in range(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return errors


def test_concurrent_create_loses_no_session(tmp_path: Path) -> None:
    store = SessionStore(str(tmp_path / "s.db"))
    workers, per_worker = 16, 25

    def work(index: int) -> None:
        for n in range(per_worker):
            store.create(protocol_id=f"p{index}", user_id=f"u{index}", state={"n": n})

    errors = _run_concurrently(workers, work)
    assert errors == []
    assert len(store.list_recent(limit=10_000)) == workers * per_worker
    store.close()


def test_concurrent_recording_appends_count_exactly(tmp_path: Path) -> None:
    store = SessionStore(str(tmp_path / "s.db"))
    session = store.create()
    workers, per_worker = 12, 30

    def work(index: int) -> None:
        for n in range(per_worker):
            store.add_recording_sample(session.id, RecordingSample(t_s=float(index * 1000 + n)))

    errors = _run_concurrently(workers, work)
    assert errors == []
    assert store.recording_sample_count(session.id) == workers * per_worker
    store.close()


def test_concurrent_updates_keep_the_store_consistent(tmp_path: Path) -> None:
    store = SessionStore(str(tmp_path / "s.db"))
    session = store.create()

    def work(index: int) -> None:
        for n in range(20):
            store.update(session.id, duration_s=float(index), state={"writer": index, "n": n})

    errors = _run_concurrently(16, work)
    assert errors == []
    final = store.get(session.id)
    assert final is not None
    assert final.duration_s in {float(i) for i in range(16)}
    store.close()


def test_concurrent_mixed_operations_never_raise(tmp_path: Path) -> None:
    store = SessionStore(str(tmp_path / "s.db"))
    seeded = [store.create(user_id="u").id for _ in range(20)]

    def work(index: int) -> None:
        for _ in range(15):
            store.create(user_id=f"u{index}")
            store.list_recent_for_user(f"u{index}", limit=5)
            store.get(seeded[index % len(seeded)])
            store.recording_aggregates(seeded[index % len(seeded)])
            store.update(seeded[index % len(seeded)], evs_grade="A")

    errors = _run_concurrently(12, work)
    assert errors == []
    store.close()


def test_file_store_enables_wal_and_busy_timeout(tmp_path: Path) -> None:
    store = SessionStore(str(tmp_path / "s.db"))
    journal = store._conn.execute("PRAGMA journal_mode").fetchone()[0]
    busy = store._conn.execute("PRAGMA busy_timeout").fetchone()[0]
    assert str(journal).lower() == "wal"
    assert int(busy) == 5000
    store.close()


def test_memory_store_keeps_busy_timeout_without_wal() -> None:
    store = SessionStore(":memory:")
    journal = store._conn.execute("PRAGMA journal_mode").fetchone()[0]
    busy = store._conn.execute("PRAGMA busy_timeout").fetchone()[0]
    assert str(journal).lower() == "memory"
    assert int(busy) == 5000
    store.close()


def test_foreign_key_cascade_removes_recordings_on_session_delete() -> None:
    store = SessionStore(":memory:")
    session = store.create()
    store.add_recording_sample(session.id, RecordingSample(t_s=1.0))
    assert store.recording_sample_count(session.id) == 1

    assert store.delete(session.id) is True
    assert store.recording_sample_count(session.id) == 0
    store.close()


def test_update_returns_none_for_missing_session() -> None:
    store = SessionStore(":memory:")
    assert store.update("does-not-exist", duration_s=1.0) is None
    store.close()


def test_operations_after_close_raise() -> None:
    store = SessionStore(":memory:")
    store.close()
    with pytest.raises(sqlite3.ProgrammingError):
        store.get("x")
