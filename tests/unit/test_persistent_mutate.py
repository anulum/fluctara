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
striping determinism, and — the reason the primitives exist — that concurrent
mutations through both the SQLite and in-memory backends lose no increment.
The concurrency tests use a file-backed WAL database with one session per
thread, mirroring the per-request engine construction in the API layer.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from fluctara.db.models import Base
from fluctara.db.persistent import PersistentEngineMixin
from tests.unit._optional import must


class _Engine(PersistentEngineMixin):
    """Minimal engine exposing the mixin primitives for direct testing."""

    _engine_name = "test_mutate"

    def __init__(self, db: Session | None = None) -> None:
        self._init_persistent(db)


def _mem_db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _file_sessionmaker(tmp_path: Path) -> sessionmaker[Session]:
    """Build a WAL file-backed session factory safe for multi-threaded writers."""
    engine = create_engine(
        f"sqlite:///{tmp_path / 'mutate.db'}",
        connect_args={"check_same_thread": False},
        poolclass=NullPool,
    )

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn: Any, _record: Any) -> None:
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA busy_timeout=5000")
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


# --- concurrency: no lost updates --------------------------------------------


class TestConcurrentMutate:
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
