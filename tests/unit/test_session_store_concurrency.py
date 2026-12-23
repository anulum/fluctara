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
from contextlib import closing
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


def test_failed_recording_batch_cannot_leak_into_the_next_commit(tmp_path: Path) -> None:
    """A rejected timestamp must roll back earlier rows and release the writer."""
    path = tmp_path / "recordings.db"
    store = SessionStore(path)
    reader = SessionStore(path)
    try:
        sid = store.create(user_id="owner").id
        store.add_recording_sample(sid, RecordingSample(0.0))
        with pytest.raises(sqlite3.IntegrityError):
            store.add_recording_batch(sid, [RecordingSample(1.0), RecordingSample(float("nan"))])
        assert store.recording_sample_count(sid) == 1
        store.update(sid, duration_s=73)
        session = reader.get(sid)
        assert session is not None and session.duration_s == 73
        store.create(user_id="other")
        assert reader.recording_sample_count(sid) == 1
    finally:
        reader.close()
        store.close()


def test_deleted_recording_target_does_not_poison_next_score(tmp_path: Path) -> None:
    """A foreign key refusal must leave the next reservation usable."""
    store = SessionStore(tmp_path / "removed.db")
    try:
        kept = store.create().id
        removed = store.create().id
        assert store.delete(removed)
        with pytest.raises(sqlite3.IntegrityError):
            store.add_recording_sample(removed, RecordingSample(1.0))
        with store.score_transaction():
            store.update(kept, evs_avg=50)
        session = store.get(kept)
        assert session is not None and session.evs_avg == 50
    finally:
        store.close()


def test_outer_transaction_owns_recording_commit(tmp_path: Path) -> None:
    """Neither append method may publish samples before the caller finishes."""
    store = SessionStore(tmp_path / "rollback.db")
    try:
        sid = store.create().id
        with pytest.raises(ValueError, match="abort"), store.score_transaction():
            store.add_recording_sample(sid, RecordingSample(1.0))
            store.add_recording_batch(sid, [RecordingSample(2.0)])
            raise ValueError("abort")
        assert store.recording_sample_count(sid) == 0
    finally:
        store.close()


def test_caught_batch_failure_rolls_back_only_that_batch(tmp_path: Path) -> None:
    """Keep the earlier score when the enclosing transaction handles a rejected row."""
    store = SessionStore(tmp_path / "nested.db")
    try:
        sid = store.create().id
        with store.score_transaction():
            store.update(sid, evs_avg=50)
            with pytest.raises(sqlite3.IntegrityError):
                store.add_recording_batch(
                    sid, [RecordingSample(1.0), RecordingSample(float("nan"))]
                )
        session = store.get(sid)
        assert session is not None and session.evs_avg == 50
        assert store.recording_sample_count(sid) == 0
    finally:
        store.close()


def test_database_rollback_preserves_the_original_recording_error(tmp_path: Path) -> None:
    """If SQLite itself aborts the transaction, its savepoint has already gone."""
    path = tmp_path / "database-abort.db"
    store = SessionStore(path)
    try:
        sid = store.create().id
        db = sqlite3.connect(path)
        try:
            db.execute(
                "CREATE TRIGGER reject_recording BEFORE INSERT ON session_recordings "
                "WHEN NEW.t_s > 0 BEGIN SELECT RAISE(ROLLBACK, 'recording refused'); END"
            )
        finally:
            db.close()
        with (
            pytest.raises(sqlite3.IntegrityError, match="recording refused"),
            store.score_transaction(),
        ):
            store.add_recording_sample(sid, RecordingSample(0.0))
            store.add_recording_sample(sid, RecordingSample(1.0))
        assert store.recording_sample_count(sid) == 0
    finally:
        store.close()


@pytest.mark.parametrize(
    ("operation", "statement"),
    [
        ("create", "INSERT ON sessions"),
        ("update", "UPDATE ON sessions"),
        ("delete", "DELETE ON sessions"),
        ("delete_recording", "DELETE ON session_recordings"),
    ],
)
def test_refused_write_releases_the_file(tmp_path: Path, operation: str, statement: str) -> None:
    """After an aborted statement another connection can reserve the file immediately."""
    path = tmp_path / "writers.db"
    store = SessionStore(path)
    try:
        sid = store.create().id
        store.add_recording_sample(sid, RecordingSample(1.0))
        with closing(sqlite3.connect(path, timeout=0)) as reader:
            reader.execute(
                f"CREATE TRIGGER refuse BEFORE {statement} "
                "BEGIN SELECT RAISE(ABORT, 'write refused'); END"
            )
            with pytest.raises(sqlite3.IntegrityError, match="write refused"):
                if operation == "create":
                    store.create()
                elif operation == "update":
                    store.update(sid, duration_s=100)
                elif operation == "delete":
                    store.delete(sid)
                else:
                    store.delete_recording(sid)
            reader.execute("BEGIN IMMEDIATE")
            reader.rollback()
        assert store.recording_sample_count(sid) == 1
    finally:
        store.close()
