# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Persistent Atomic Mutate
"""Tests for the atomic read-modify-write primitives of PersistentEngineMixin.

Covers ``_store_if_absent`` (get-or-create without clobber), ``_mutate``
(create-default, abort, and missing-without-default paths), ``_key_lock``
striping determinism, the refusal of a nested stripe acquisition in one thread
(whether or not the two keys share a stripe, with nothing written and the held
stripe released), and — the reason the primitives exist — that concurrent
mutations through both the SQLite and in-memory backends lose no increment.
The concurrency tests use a file-backed WAL database with one session per
thread, mirroring the per-request engine construction in the API layer.
"""

from __future__ import annotations

import itertools
import sqlite3
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base
from fluctara.db.persistent import NestedStripeLockError, PersistentEngineMixin
from tests.orm_session_support import owned_session
from tests.unit._optional import must


class _Engine(PersistentEngineMixin):
    """Minimal engine exposing the mixin primitives for direct testing."""

    _engine_name = "test_mutate"

    def __init__(self, db: Session | None = None) -> None:
        self._init_persistent(db)


def _mem_db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return owned_session(engine)


def _file_sessionmaker(tmp_path: Path, *, busy_ms: int = 5000) -> sessionmaker[Session]:
    """Build a WAL file-backed session factory safe for multi-threaded writers."""
    engine = create_engine(
        sqlite_url_for_path(tmp_path / "mutate.db"),
        connect_args={"check_same_thread": False},
        poolclass=NullPool,
    )

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn: Any, _record: Any) -> None:
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute(f"PRAGMA busy_timeout={busy_ms}")
        cur.close()

    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


def _run_concurrently(workers: int, work: Callable[[int], None]) -> None:
    """Release ``workers`` threads from a common barrier to maximise contention."""
    barrier = threading.Barrier(workers)
    errors: list[BaseException] = []

    def runner(index: int) -> None:
        barrier.wait()
        try:
            work(index)
        except BaseException as exc:  # noqa: BLE001 — surfaced via assertion below
            errors.append(exc)

    threads = [threading.Thread(target=runner, args=(i,)) for i in range(workers)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert not errors, errors


# --- _store_if_absent ---------------------------------------------------------


class TestStoreIfAbsent:
    def test_inserts_when_absent_then_returns_existing(self) -> None:
        eng = _Engine(_mem_db())
        first = eng._store_if_absent("thing", "k", {"v": 1}, user_id="u")
        assert first == {"v": 1}
        # A second call with different data must keep the original record.
        second = eng._store_if_absent("thing", "k", {"v": 999})
        assert second == {"v": 1}

    def test_mem_backend_get_or_create(self) -> None:
        eng = _Engine()  # no db → in-memory fallback
        assert eng._store_if_absent("thing", "k", {"v": 1})["v"] == 1
        assert eng._store_if_absent("thing", "k", {"v": 2})["v"] == 1


# --- _mutate ------------------------------------------------------------------


class TestMutate:
    def test_missing_without_default_returns_none(self) -> None:
        eng = _Engine(_mem_db())
        assert eng._mutate("thing", "ghost", lambda d: d) is None

    def test_creates_from_default_when_absent(self) -> None:
        eng = _Engine(_mem_db())

        def _bump(d: dict[str, Any]) -> dict[str, Any]:
            d["n"] = d.get("n", 0) + 1
            return d

        out = eng._mutate("c", "k", _bump, create_default=lambda: {"n": 0})
        assert out == {"n": 1}

    def test_abort_does_not_store(self) -> None:
        eng = _Engine(_mem_db())
        eng._store("c", "k", {"n": 5})
        assert eng._mutate("c", "k", lambda d: None) is None
        # Record is untouched after an aborted mutation.
        assert eng._load("c", "k") == {"n": 5}

    def test_mem_backend_mutation(self) -> None:
        eng = _Engine()
        eng._store("c", "k", {"n": 1})

        def _bump(d: dict[str, Any]) -> dict[str, Any]:
            d["n"] += 1
            return d

        assert must(eng._mutate("c", "k", _bump))["n"] == 2
        assert eng._mutate("c", "missing", _bump) is None


# --- _key_lock ----------------------------------------------------------------


class TestKeyLock:
    def test_same_key_same_lock(self) -> None:
        eng = _Engine()
        assert eng._key_lock("t", "a") is eng._key_lock("t", "a")

    def test_lock_shared_across_instances(self) -> None:
        # Per-request engines must share the process-wide stripe array.
        assert _Engine()._key_lock("t", "a") is _Engine()._key_lock("t", "a")

    def test_distinct_keys_within_stripe_range(self) -> None:
        eng = _Engine()
        locks = {id(eng._key_lock("t", str(i))) for i in range(200)}
        assert 1 < len(locks) <= eng._MUTATION_STRIPES


# --- nested stripe acquisition ------------------------------------------------


class TestStripeLockNesting:
    """A thread that holds a stripe is refused every further stripe at once."""

    def test_nested_mutate_raises_and_writes_nothing(self) -> None:
        eng = _Engine(_mem_db())
        eng._store("c", "outer", {"n": 0})

        def _nest(d: dict[str, Any]) -> dict[str, Any]:
            eng._mutate("c", "inner", lambda x: x, create_default=dict)
            return {**d, "n": 1}

        with pytest.raises(NestedStripeLockError, match="leaf locks"):
            eng._mutate("c", "outer", _nest)
        assert eng._load("c", "outer") == {"n": 0}
        assert eng._load("c", "inner") is None
        # The outer stripe was released and the thread's marker cleared.
        assert must(eng._mutate("c", "outer", lambda d: {**d, "n": 2}))["n"] == 2

    def test_refused_whether_or_not_the_keys_share_a_stripe(self) -> None:
        # Without the refusal, a key on the held stripe blocks this thread for
        # ever; a key on another stripe risks a deadlock between two threads.
        eng = _Engine()
        outer = eng._key_lock("outer", "k")
        keys = (str(i) for i in itertools.count())
        same = next(k for k in keys if eng._key_lock("inner", k) is outer)
        other = next(k for k in keys if eng._key_lock("inner", k) is not outer)
        for inner in (same, other):
            with outer, pytest.raises(NestedStripeLockError):
                eng._store_if_absent("inner", inner, {"n": 1})
            assert eng._load("inner", inner) is None
        assert eng._store_if_absent("inner", same, {"n": 1}) == {"n": 1}

    def test_other_threads_wait_instead_of_failing(self) -> None:
        eng = _Engine()
        holding, release, acquired = threading.Event(), threading.Event(), threading.Event()

        def holder() -> None:
            with eng._key_lock("c", "k"):
                holding.set()
                release.wait(120)

        def waiter() -> None:
            with eng._key_lock("c", "k"):
                acquired.set()

        first = threading.Thread(target=holder)
        first.start()
        assert holding.wait(120)
        second = threading.Thread(target=waiter)
        second.start()
        # The second thread blocks on the held stripe; it is not refused.
        assert not acquired.wait(0.2)
        release.set()
        assert acquired.wait(120)
        first.join(120)
        second.join(120)

    def test_message_names_stripes_not_entity_keys(self) -> None:
        eng = _Engine()
        with (
            eng._key_lock("profile", "outer-account"),
            pytest.raises(NestedStripeLockError) as refused,
        ):
            eng._store_if_absent("profile", "inner-account", {})
        message = str(refused.value)
        assert "mutation stripe" in message
        assert "account" not in message


# --- concurrency: no lost updates --------------------------------------------


class TestConcurrentMutate:
    @pytest.mark.parametrize("outcome", ["commit", "abort", "raise"])
    def test_busy_writer_retries_with_fresh_data_and_releases_the_session(
        self, tmp_path: Path, outcome: str
    ) -> None:
        """A competing connection holds the first writer slot and then commits."""
        maker = _file_sessionmaker(tmp_path, busy_ms=0)
        with maker() as seed:
            _Engine(seed)._store("c", "k", {"n": 0})
        with maker() as rival, maker() as session:
            rival.connection().exec_driver_sql("BEGIN IMMEDIATE")
            seen: list[int] = []

            def bump(row: dict[str, Any]) -> dict[str, Any] | None:
                """Release the competing writer after a busy acquisition and force a stale CAS."""
                seen.append(row["n"])
                if len(seen) == 2:
                    _Engine(rival)._store("c", "k", {"n": 10})
                if row["n"] == 10:
                    if outcome == "abort":
                        return None
                    if outcome == "raise":
                        raise ValueError("caller rejected change")
                return {"n": row["n"] + 1}

            store = _Engine(session)
            if outcome == "raise":
                with pytest.raises(ValueError, match="caller rejected change"):
                    store._mutate("c", "k", bump)
            else:
                result = store._mutate("c", "k", bump)
                assert result == ({"n": 11} if outcome == "commit" else None)
            assert seen == [0, 0, 10]
            assert not session.in_transaction()
            assert _Engine(rival)._load("c", "k") == {"n": 11 if outcome == "commit" else 10}

    @pytest.mark.parametrize("limit", [1, 32])
    def test_persistent_busy_surfaces_original_error_without_leaking_transaction(
        self, tmp_path: Path, limit: int
    ) -> None:
        """A busy lock gets at most one retry within the existing attempt budget."""
        maker = _file_sessionmaker(tmp_path, busy_ms=0)
        with maker() as seed:
            _Engine(seed)._store("c", "k", {"n": 0})
        with maker() as rival, maker() as session:
            rival.connection().exec_driver_sql("BEGIN IMMEDIATE")
            store = _Engine(session)
            seen: list[int] = []

            def bump(row: dict[str, Any]) -> dict[str, Any]:
                """Track exactly how often the operation was attempted."""
                seen.append(row["n"])
                return {"n": row["n"] + 1}

            with pytest.raises(OperationalError) as exc:
                store._mutate("c", "k", bump, max_retries=limit)
            assert isinstance(exc.value.orig, sqlite3.OperationalError)
            assert exc.value.orig.sqlite_errorcode == sqlite3.SQLITE_BUSY
            assert seen == [0] * min(limit, 2)
            assert not session.in_transaction()
            rival.rollback()
            assert store._load("c", "k") == {"n": 0}

    def test_a_database_that_disappears_is_not_mistaken_for_a_busy_one(
        self, tmp_path: Path
    ) -> None:
        """A connection that cannot be opened for the write fails at once, without a retry."""
        folder = tmp_path / "store"
        folder.mkdir()
        maker = _file_sessionmaker(folder)
        with maker() as seed:
            _Engine(seed)._store("c", "k", {"n": 0})
        moved = tmp_path / "moved"
        seen: list[int] = []

        def lose_the_folder(row: dict[str, Any]) -> dict[str, Any]:
            """Move the database away after it was read and before it is written."""
            seen.append(row["n"])
            folder.rename(moved)
            return {"n": row["n"] + 1}

        with maker() as session, pytest.raises(OperationalError, match="unable to open") as lost:
            _Engine(session)._mutate("c", "k", lose_the_folder)
        assert lost.value.statement != "BEGIN IMMEDIATE"
        assert seen == [0]
        with _file_sessionmaker(moved)() as kept:
            assert _Engine(kept)._load("c", "k") == {"n": 0}

    def test_read_only_database_never_replays_a_callback(self, tmp_path: Path) -> None:
        """A permanent SQLite denial must not enter the busy retry path."""
        maker = _file_sessionmaker(tmp_path)
        with maker() as seed:
            _Engine(seed)._store("c", "k", {"n": 0})
        with maker() as session:

            @event.listens_for(session.get_bind(), "connect")
            def read_only(connection: sqlite3.Connection, _record: Any) -> None:
                """Enforce a real SQLite write refusal on each new connection."""
                connection.execute("PRAGMA query_only=ON")

            seen: list[int] = []

            def bump(row: dict[str, Any]) -> dict[str, Any]:
                """Record each attempted update."""
                seen.append(row["n"])
                return {"n": row["n"] + 1}

            with pytest.raises(OperationalError) as exc:
                _Engine(session)._mutate("c", "k", bump)
            assert isinstance(exc.value.orig, sqlite3.OperationalError)
            assert exc.value.orig.sqlite_errorcode == sqlite3.SQLITE_READONLY
            assert not session.in_transaction()
            assert seen == [0]

    def test_sustained_conflicts_keep_callbacks_free_of_writer_locks(self, tmp_path: Path) -> None:
        """A rival can read and commit on every callback, even after backoff saturates."""
        maker = _file_sessionmaker(tmp_path, busy_ms=0)
        with maker() as seed:
            _Engine(seed)._store("c", "k", {"n": 0})
        seen: list[int] = []
        retry_after = 0.0

        def race(row: dict[str, Any]) -> dict[str, Any]:
            """Change the version on all but the last allowed attempt."""
            nonlocal retry_after
            assert time.monotonic() >= retry_after
            with maker() as rival:
                other = _Engine(rival)
                assert other._load("c", "k") == row
                seen.append(row["n"])
                if len(seen) < 32:
                    other._store("c", "k", {"n": row["n"] + 1})
            # Slow three stale attempts after the eighth conflict threshold.
            # Measure only the wait *after* the callback, excluding its own work.
            # Scheduling can lengthen a retry, so only assert a lower bound.
            if 8 <= len(seen) <= 10:
                work = 0.010 if len(seen) == 8 else 0.025
                time.sleep(work)
                retry_after = time.monotonic() + 2 * work
            return {"n": row["n"] + 1}

        with maker() as session:
            result = _Engine(session)._mutate("c", "k", race)
            assert result == {"n": 32}
            assert seen == list(range(32))
            assert not session.in_transaction()

    def test_db_increments_are_not_lost(self, tmp_path: Path) -> None:
        maker = _file_sessionmaker(tmp_path)
        _Engine(maker())._store("c", "k", {"n": 0})
        workers, per_worker = 16, 25

        def work(_i: int) -> None:
            eng = _Engine(maker())
            for _ in range(per_worker):
                eng._mutate("c", "k", lambda d: {**d, "n": d["n"] + 1})

        _run_concurrently(workers, work)
        final = _Engine(maker())._load("c", "k")
        assert final is not None
        assert final["n"] == workers * per_worker

    def test_mem_increments_are_not_lost(self) -> None:
        eng = _Engine()
        eng._store("c", "k", {"n": 0})
        workers, per_worker = 12, 30

        def work(_i: int) -> None:
            for _ in range(per_worker):
                eng._mutate("c", "k", lambda d: {**d, "n": d["n"] + 1})

        _run_concurrently(workers, work)
        loaded = eng._load("c", "k")
        assert loaded is not None
        assert loaded["n"] == workers * per_worker

    def test_concurrent_get_or_create_yields_one_record(self, tmp_path: Path) -> None:
        maker = _file_sessionmaker(tmp_path)

        def work(_i: int) -> None:
            _Engine(maker())._store_if_absent("c", "shared", {"owner": "first"})

        _run_concurrently(16, work)
        eng = _Engine(maker())
        # Exactly one logical record survives the creation race.
        assert eng._load("c", "shared") == {"owner": "first"}
        assert eng._count_entities("c") == 1


class TestMemoryCounts:
    """Owner counts follow inserts, reassignment, mutation and both delete paths."""

    def test_owner_changes_match_the_database(self) -> None:
        """Run the same operations against memory and SQLite and compare every scope."""
        for engine in (_Engine(), _Engine(_mem_db())):
            engine._store("event", "one", {"v": 1})
            assert engine._count_entities("event") == 1
            assert engine._count_entities("event", "a") == 0
            engine._store("event", "one", {"v": 2}, user_id="a")
            engine._store("event", "one", {"v": 3})
            assert engine._count_entities("event", "a") == 1
            engine._store_if_absent("event", "one", {"v": 4}, user_id="b")
            assert engine._count_entities("event", "b") == 0
            engine._store("event", "one", {"v": 5}, user_id="b")
            engine._store("other", "one", {"v": 6}, user_id="a")
            assert engine._count_entities("event", "a") == 0
            assert engine._count_entities("event", "b") == 1
            assert engine._count_entities("event") == 1
            assert not engine._delete_owned("event", "one", "a")
            assert engine._delete_owned("event", "one", "b")
            assert not engine._delete("event", "one")
            assert engine._count_entities("event") == 0
            assert engine._count_entities("event", "b") == 0
            assert engine._count_entities("other", "a") == 1
            assert engine._delete("other", "one")
            assert engine._count_entities("other") == 0

    def test_composite_prefix_matches_the_memory_listing(self) -> None:
        """A colon may separate nested types or form part of an identifier."""
        engine = _Engine()
        engine._store("item", "part:one", {}, user_id="a")
        engine._store("item:part", "two", {}, user_id="b")
        engine._store("item", "three", {}, user_id="a")
        for kind, expected in (("item", 3), ("item:part", 2)):
            assert engine._count_entities(kind) == expected
            for owner in (None, "a", "b", "absent"):
                assert engine._count_entities(kind, owner) == len(
                    engine._list_entities(kind, owner)
                )

    def test_concurrent_writers_keep_independent_owner_totals(self) -> None:
        """Many keys can update the same account total at once."""
        engine = _Engine()

        def write(index: int) -> None:
            for number in range(100):
                key = f"{index}:{number}"
                engine._store("sample", key, {"n": number}, user_id="a")
                if number % 2:
                    engine._store("sample", key, {"n": number}, user_id="b")
                else:
                    assert engine._delete_owned("sample", key, "a")

        _run_concurrently(8, write)
        assert engine._count_entities("sample") == 400
        assert engine._count_entities("sample", "a") == 0
        assert engine._count_entities("sample", "b") == 400
        assert len(engine._list_entities("sample", "b", limit=None)) == 400
