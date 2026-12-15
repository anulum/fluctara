# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multi-process concurrency and shared runtime-state tests
"""End-to-end multi-process verification of database concurrency and shared runtime state.

Exercises two real OS worker processes (``spawn`` start method) against:
- ``PersistentEngineMixin._mutate`` and ``_store_if_absent`` optimistic CAS + ``BEGIN IMMEDIATE``,
- ``UserStore`` SQLite WAL + ``busy_timeout`` + ``foreign_keys`` under concurrent sign-up,
- ``RateLimiterMiddleware`` and ``QuotaManagerMiddleware`` via ``create_app()`` and
  ``FLUCTARA_SHARED_COUNTERS_DB_PATH``,
- ``ClosedLoopStateMirror`` across REST routes, adaptation ingestion, cross-worker stop,
  and ``PUR-BIOMETRIC`` withdrawal.
"""

from __future__ import annotations

import importlib
import multiprocessing as mp
import os
import sqlite3
import subprocess
import sys
import threading
import time
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from multiprocessing.process import BaseProcess
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from fluctara import config as fluctara_config
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.closedloop.provider import (
    forget_coordinator,
    get_coordinator,
    get_demo_coordinator,
    get_state_mirror,
    reset_coordinators,
    set_state_mirror,
)
from fluctara.closedloop.state_mirror import ClosedLoopStateMirror
from fluctara.contracts.frames import AuthorizationReference
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.field_seal import PHISealKeyUnset
from fluctara.db.models import Base, GenericStore
from fluctara.db.persistent import ConcurrentMutationError, PersistentEngineMixin
from fluctara.devices.frames import SignalChannel, SignalFrameFactory
from fluctara.middleware import quota_manager as qm
from fluctara.middleware.shared_counters import (
    RedisSharedCounterStore,
    SqliteSharedCounterStore,
    create_shared_counter_store,
)
from fluctara.platform.auth import create_token
from fluctara.platform.sqlite_paths import init_sqlite_wal
from fluctara.platform.store import UserStore
from fluctara.server import create_app
from fluctara.sleep.observations import SleepRecordConflict
from fluctara.sleep.orm_store import ORMSleepStore


class _CounterStore(PersistentEngineMixin):
    """Minimal engine exposing GenericStore atomic primitives."""

    _engine_name = "mp_counter"

    def __init__(self, db: Session | None = None) -> None:
        self._init_persistent(db)


class _DeterministicLoopEngine:
    """Rule engine emitting one deterministic frequency delta per evaluation."""

    def evaluate_rules(self, metrics: object, elapsed: object) -> list[dict[str, object]]:
        """Return one fixed frequency adjustment outcome."""
        del metrics, elapsed
        return [
            {
                "rule_name": "mp-step",
                "param_index": 0,
                "adjustment": 0.5,
                "confidence": 0.9,
            }
        ]


def _make_wal_sessionmaker(db_path: Path) -> sessionmaker[Session]:
    """Open a WAL SQLite engine with NullPool suitable for multi-process workers."""
    engine = create_engine(
        sqlite_url_for_path(db_path),
        connect_args={"check_same_thread": False, "timeout": 15.0},
        poolclass=NullPool,
    )

    @event.listens_for(engine, "connect")
    def _pragmas(dbapi_conn: Any, _record: Any) -> None:
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA busy_timeout = 5000")
        cur.execute("PRAGMA journal_mode = WAL")
        cur.execute("PRAGMA foreign_keys = ON")
        cur.close()

    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)


def _reap_spawned_processes(processes: Sequence[BaseProcess]) -> None:
    """Terminate and join any still-live spawned worker processes on test exit."""
    for proc in processes:
        if proc.is_alive():
            proc.terminate()
    for proc in processes:
        if proc.is_alive():
            proc.join(timeout=5.0)
    for proc in processes:
        if proc.is_alive():
            proc.kill()
            proc.join(timeout=5.0)


def _worker_sleep_until_terminated(started_event: Any) -> None:
    """Signal readiness and wait until the parent test reaps this worker."""
    started_event.set()
    time.sleep(60.0)


# --- Top-level picklable OS worker entry points (spawn) ----------------------


def _worker_mutate_counter(
    db_path_str: str,
    increments: int,
    barrier: Any,
    result_queue: Any,
) -> None:
    """Increment a shared GenericStore counter ``increments`` times from a worker process."""
    maker = _make_wal_sessionmaker(Path(db_path_str))
    barrier.wait(timeout=30)
    try:
        for _ in range(increments):
            with maker() as session:
                store = _CounterStore(session)

                def _bump(current: dict[str, Any]) -> dict[str, Any]:
                    # Brief pause inside mutate widens the read-modify overlap so a
                    # process-local stripe lock without DB CAS loses updates reliably.
                    time.sleep(0.001)
                    return {**current, "n": int(current["n"]) + 1}

                store._mutate("counter", "shared", _bump)
        result_queue.put(("ok", increments))
    except BaseException as exc:
        result_queue.put(("err", f"{type(exc).__name__}: {exc}"))


def _worker_store_if_absent(
    db_path_str: str,
    worker_id: int,
    barrier: Any,
    result_queue: Any,
) -> None:
    """Race to create the same entity across OS processes using ``_store_if_absent``."""
    maker = _make_wal_sessionmaker(Path(db_path_str))
    barrier.wait(timeout=30)
    try:
        with maker() as session:
            winner = _CounterStore(session)._store_if_absent(
                "singleton",
                "only-one",
                {"owner": f"worker-{worker_id}"},
                user_id=f"u-{worker_id}",
            )
        result_queue.put(("ok", winner))
    except BaseException as exc:
        result_queue.put(("err", f"{type(exc).__name__}: {exc}"))


def _worker_user_store_signup(
    auth_db_str: str,
    worker_id: int,
    accounts_per_worker: int,
    barrier: Any,
    result_queue: Any,
) -> None:
    """Create distinct and colliding accounts concurrently in ``UserStore``."""
    store = UserStore(auth_db_str)
    barrier.wait(timeout=30)
    created = 0
    duplicate_won = False
    try:
        for index in range(accounts_per_worker):
            store.create_user(
                f"w{worker_id}-u{index}@example.test",
                f"Worker {worker_id} User {index}",
                "Passphrase-12345!",
            )
            created += 1
        try:
            store.create_user(
                "shared-race@example.test",
                f"Race Winner {worker_id}",
                "Passphrase-12345!",
            )
            duplicate_won = True
        except ValueError:
            duplicate_won = False
        result_queue.put(("ok", created, duplicate_won))
    except BaseException as exc:
        result_queue.put(("err", f"{type(exc).__name__}: {exc}"))


def _worker_shared_rate_limit(
    counters_db_str: str,
    auth_db_str: str,
    app_db_str: str,
    auth_secret: str,
    client_ip: str,
    requests_count: int,
    barrier: Any,
    result_queue: Any,
) -> None:
    """Send auth login probes through ``create_app()`` in an isolated worker process."""
    os.environ["FLUCTARA_DB_PATH"] = app_db_str
    os.environ["FLUCTARA_AUTH_DB_PATH"] = auth_db_str
    os.environ["FLUCTARA_AUTH_SECRET"] = auth_secret
    os.environ["FLUCTARA_SHARED_COUNTERS_DB_PATH"] = counters_db_str
    os.environ["FLUCTARA_AUTH_RATE_LIMIT_REQUESTS"] = "4"
    os.environ["FLUCTARA_AUTH_GLOBAL_RATE_LIMIT_REQUESTS"] = "6"
    os.environ["FLUCTARA_AUTH_RATE_LIMIT_WINDOW_SECONDS"] = "60"
    os.environ["FLUCTARA_TRUSTED_PROXIES"] = "testclient"
    os.environ.pop("FLUCTARA_DEV_MODE", None)
    barrier.wait(timeout=30)
    try:
        app = create_app()
        statuses: list[tuple[int, str | None]] = []
        with TestClient(app) as client:
            for _ in range(requests_count):
                resp = client.post(
                    "/api/v1/auth/login",
                    json={"email": f"probe-{client_ip}@example.test", "password": "wrong"},
                    headers={"X-Forwarded-For": client_ip},
                )
                statuses.append((resp.status_code, resp.headers.get("X-RateLimit-Scope")))
        result_queue.put(("ok", statuses))
    except BaseException as exc:
        result_queue.put(("err", f"{type(exc).__name__}: {exc}"))


def _worker_shared_quota(
    counters_db_str: str,
    auth_db_str: str,
    app_db_str: str,
    auth_secret: str,
    path: str,
    requests_count: int,
    barrier: Any,
    result_queue: Any,
) -> None:
    """Send authenticated requests through ``create_app()`` to exercise shared quotas."""
    os.environ["FLUCTARA_DB_PATH"] = app_db_str
    os.environ["FLUCTARA_AUTH_DB_PATH"] = auth_db_str
    os.environ["FLUCTARA_AUTH_SECRET"] = auth_secret
    os.environ["FLUCTARA_SHARED_COUNTERS_DB_PATH"] = counters_db_str
    qm.TIER_QUOTAS["free"] = 5
    qm.RESOURCE_QUOTAS["free"]["sessions"] = 3
    barrier.wait(timeout=30)
    try:
        app = create_app()
        token = create_token("quota-shared-user", auth_secret)
        headers = {"Authorization": f"Bearer {token}"}
        outcomes: list[tuple[int, str | None]] = []
        with TestClient(app) as client:
            for _ in range(requests_count):
                resp = client.get(path, headers=headers)
                detail = resp.json().get("detail") if resp.status_code == 429 else None
                outcomes.append((resp.status_code, detail))
        result_queue.put(("ok", outcomes))
    except BaseException as exc:
        result_queue.put(("err", f"{type(exc).__name__}: {exc}"))


def _worker_closedloop_driver(
    mirror_db_str: str,
    auth_secret: str,
    phi_key: str,
    ready_event: Any,
    stopped_event: Any,
    erased_event: Any,
    result_queue: Any,
) -> None:
    """Run an account's closed-loop coordinator in Process A and check cross-worker control."""
    os.environ["FLUCTARA_CLOSEDLOOP_STATE_DB_PATH"] = mirror_db_str
    os.environ["FLUCTARA_AUTH_SECRET"] = auth_secret
    os.environ["FLUCTARA_PHI_ENCRYPTION_KEY"] = phi_key
    reset_coordinators()
    try:
        coord = get_coordinator("alice-mp")
        coord.configure(loop_engine=_DeterministicLoopEngine())
        coord.start()
        first = coord.on_data({"eeg_channels": [[0.1]]})
        second = coord.on_data({"eeg_channels": [[0.2]]})
        # Demo loop must stay process-local and never touch the mirror DB.
        demo = get_demo_coordinator("alice-mp")
        demo.start()
        ready_event.set()

        assert stopped_event.wait(timeout=30), "timed out waiting for Worker B stop"
        after_stop_event = coord.on_data({"eeg_channels": [[0.3]]})
        after_stop_status = coord.status()

        assert erased_event.wait(timeout=30), "timed out waiting for Worker B biometric erasure"
        after_erase_event = coord.on_data({"eeg_channels": [[0.4]]})
        after_erase_status = coord.status()
        after_erase_history = coord.history(10)

        result_queue.put(
            (
                "ok",
                {
                    "first_action": first["action"] if first else None,
                    "second_action": second["action"] if second else None,
                    "after_stop_event": after_stop_event,
                    "after_stop_status": after_stop_status,
                    "after_erase_event": after_erase_event,
                    "after_erase_status": after_erase_status,
                    "after_erase_history": after_erase_history,
                },
            )
        )
    except BaseException as exc:
        ready_event.set()
        result_queue.put(("err", f"{type(exc).__name__}: {exc}"))
    finally:
        reset_coordinators()


def _worker_closedloop_observer(
    mirror_db_str: str,
    app_db_str: str,
    auth_db_str: str,
    auth_secret: str,
    phi_key: str,
    ready_event: Any,
    stopped_event: Any,
    erased_event: Any,
    result_queue: Any,
) -> None:
    """Inspect, stop, and biometrically erase Process A's loop from Process B via REST/provider."""
    os.environ["FLUCTARA_CLOSEDLOOP_STATE_DB_PATH"] = mirror_db_str
    os.environ["FLUCTARA_DB_PATH"] = app_db_str
    os.environ["FLUCTARA_AUTH_DB_PATH"] = auth_db_str
    os.environ["FLUCTARA_AUTH_SECRET"] = auth_secret
    os.environ["FLUCTARA_PHI_ENCRYPTION_KEY"] = phi_key
    reset_coordinators()
    try:
        assert ready_event.wait(timeout=30), "timed out waiting for Worker A startup"
        app = create_app()
        headers = {"Authorization": f"Bearer {create_token('alice-mp', auth_secret)}"}
        with TestClient(app) as client:
            status_running = client.get("/api/v1/closedloop/status", headers=headers).json()
            status_repeat = client.get("/api/v1/closedloop/status", headers=headers).json()
            history_running = client.get("/api/v1/closedloop/history?n=10", headers=headers).json()
            stop_resp = client.post("/api/v1/closedloop/stop", headers=headers).json()
            status_stopped = client.get("/api/v1/closedloop/status", headers=headers).json()
            history_stopped = client.get("/api/v1/closedloop/history?n=10", headers=headers).json()

        stopped_event.set()
        # Give Worker A a brief window to observe the stop before erasure.
        time.sleep(0.15)
        erased_count = forget_coordinator("alice-mp", cast(Session, None))
        erased_again = forget_coordinator("alice-mp", cast(Session, None))
        erased_event.set()

        result_queue.put(
            (
                "ok",
                {
                    "status_running": status_running,
                    "status_repeat": status_repeat,
                    "history_running": history_running,
                    "stop_resp": stop_resp,
                    "status_stopped": status_stopped,
                    "history_stopped": history_stopped,
                    "erased_count": erased_count,
                    "erased_again": erased_again,
                },
            )
        )
    except BaseException as exc:
        stopped_event.set()
        erased_event.set()
        result_queue.put(("err", f"{type(exc).__name__}: {exc}"))
    finally:
        reset_coordinators()


# --- 1. GenericStore multi-process CAS & retry tests -------------------------


def test_two_processes_mutate_same_entity_without_lost_updates(tmp_path: Path) -> None:
    """Two real worker processes mutating one entity concurrently lose zero increments."""
    db_path = tmp_path / "mutate_mp.db"
    maker = _make_wal_sessionmaker(db_path)
    with maker() as seed:
        _CounterStore(seed)._store("counter", "shared", {"n": 0}, user_id="u1")

    ctx = mp.get_context("spawn")
    barrier = ctx.Barrier(2)
    queue: Any = ctx.Queue()
    increments_per_worker = 50
    workers = [
        ctx.Process(
            target=_worker_mutate_counter,
            args=(str(db_path), increments_per_worker, barrier, queue),
        )
        for _ in range(2)
    ]
    try:
        for proc in workers:
            proc.start()
        for proc in workers:
            proc.join(timeout=60)
            assert proc.exitcode == 0
    finally:
        _reap_spawned_processes(workers)

    outcomes = [queue.get(timeout=5) for _ in range(2)]
    assert outcomes == [("ok", increments_per_worker), ("ok", increments_per_worker)]

    with maker() as verify:
        row = (
            verify.query(GenericStore)
            .filter_by(engine="mp_counter", entity_type="counter", entity_id="shared")
            .one()
        )
        loaded = _CounterStore(verify)._load("counter", "shared")
        assert loaded == {"n": increments_per_worker * 2}
        assert row.version == increments_per_worker * 2 + 1


def test_two_processes_store_if_absent_preserves_winner(tmp_path: Path) -> None:
    """Concurrent cross-process ``_store_if_absent`` converges on one winning entity."""
    db_path = tmp_path / "absent_mp.db"
    _make_wal_sessionmaker(db_path)

    ctx = mp.get_context("spawn")
    barrier = ctx.Barrier(2)
    queue: Any = ctx.Queue()
    workers = [
        ctx.Process(
            target=_worker_store_if_absent,
            args=(str(db_path), idx, barrier, queue),
        )
        for idx in range(2)
    ]
    try:
        for proc in workers:
            proc.start()
        for proc in workers:
            proc.join(timeout=60)
            assert proc.exitcode == 0
    finally:
        _reap_spawned_processes(workers)

    outcomes = [queue.get(timeout=5) for _ in range(2)]
    assert all(item[0] == "ok" for item in outcomes)
    assert outcomes[0][1] == outcomes[1][1]
    assert outcomes[0][1]["owner"] in {"worker-0", "worker-1"}

    maker = _make_wal_sessionmaker(db_path)
    with maker() as verify:
        rows = verify.query(GenericStore).filter_by(engine="mp_counter").all()
        assert len(rows) == 1
        assert rows[0].version == 1


def test_mutate_retries_optimistic_version_conflict_and_preserves_concurrent_write(
    tmp_path: Path,
) -> None:
    """A mid-mutation commit from another session triggers retry without losing updates."""
    db_path = tmp_path / "cas_retry.db"
    maker = _make_wal_sessionmaker(db_path)
    with maker() as seed:
        _CounterStore(seed)._store("counter", "k", {"n": 0}, user_id="u1")

    attempts = 0

    def _bump_with_one_race(current: dict[str, Any]) -> dict[str, Any]:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            with maker() as rival:
                _CounterStore(rival)._store("counter", "k", {"n": int(current["n"]) + 10})
        return {**current, "n": int(current["n"]) + 1}

    with maker() as s1:
        result = _CounterStore(s1)._mutate("counter", "k", _bump_with_one_race, user_id="u2")

    assert attempts == 2
    assert result == {"n": 11}
    with maker() as verify:
        row = verify.query(GenericStore).filter_by(entity_id="k").one()
        assert row.version == 3
        assert row.user_id == "u2"
        assert _CounterStore(verify)._load("counter", "k") == {"n": 11}


def test_mutate_handles_create_abort_create_race_and_dirty_session(tmp_path: Path) -> None:
    """Create-path abort writes nothing, create conflict retries, and dirty writes survive."""
    db_path = tmp_path / "cas_edges.db"
    maker = _make_wal_sessionmaker(db_path)

    # 1. Create-default followed by callback returning None aborts without writing.
    with maker() as s1:
        aborted = _CounterStore(s1)._mutate(
            "counter", "abort-create", lambda _d: None, create_default=lambda: {"n": 0}
        )
        assert aborted is None
        assert _CounterStore(s1)._load("counter", "abort-create") is None

    # 2. Rival inserts the row while attempt 1 prepares its default; attempt 2 updates it.
    create_attempts = 0

    def _create_with_race(current: dict[str, Any]) -> dict[str, Any]:
        nonlocal create_attempts
        create_attempts += 1
        if create_attempts == 1:
            with maker() as rival:
                _CounterStore(rival)._store("counter", "race-create", {"n": 5})
        return {**current, "n": int(current["n"]) + 1}

    with maker() as s2:
        created = _CounterStore(s2)._mutate(
            "counter", "race-create", _create_with_race, create_default=lambda: {"n": 0}
        )
    assert create_attempts == 2
    assert created == {"n": 6}

    # 3. Pre-existing dirty ORM objects in the same session are preserved across _mutate.
    with maker() as s3:
        _CounterStore(s3)._store("counter", "dirty-target", {"n": 1})
        s3.add(
            GenericStore(
                engine="mp_counter",
                entity_type="companion",
                entity_id="sibling",
                data_json='{"kept": true}',
            )
        )
        updated = _CounterStore(s3)._mutate(
            "counter", "dirty-target", lambda d: {**d, "n": int(d["n"]) + 1}
        )
        assert updated == {"n": 2}
    with maker() as verify:
        assert _CounterStore(verify)._load("companion", "sibling") == {"kept": True}
        assert _CounterStore(verify)._load("counter", "dirty-target") == {"n": 2}

    # 4. Pending ORM add before _store() is also preserved via _has_uncommitted_writes().
    with maker() as s4:
        s4.add(
            GenericStore(
                engine="mp_counter",
                entity_type="companion",
                entity_id="store-sibling",
                data_json='{"also_kept": true}',
            )
        )
        _CounterStore(s4)._store("counter", "store-target", {"n": 9})
    with maker() as verify2:
        assert _CounterStore(verify2)._load("companion", "store-sibling") == {"also_kept": True}
        assert _CounterStore(verify2)._load("counter", "store-target") == {"n": 9}

    # 5. In-memory fallback covers create_default and abort paths cleanly.
    mem = _CounterStore()
    assert mem._mutate(
        "counter", "mem-k", lambda d: {**d, "n": d["n"] + 1}, create_default=lambda: {"n": 0}
    ) == {"n": 1}
    assert mem._mutate("counter", "mem-k", lambda _d: None) is None


def test_mutate_and_store_if_absent_exhaust_bounded_retries_and_validate_bounds(
    tmp_path: Path,
) -> None:
    """Persistent version conflicts fail cleanly after ``max_retries`` with safe errors."""
    db_path = tmp_path / "cas_exhaust.db"
    maker = _make_wal_sessionmaker(db_path)
    with maker() as seed:
        _CounterStore(seed)._store("counter", "hot-account-id", {"n": 0})

    with maker() as session:
        store = _CounterStore(session)
        with pytest.raises(ValueError, match="max_retries must be at least 1"):
            store._mutate("counter", "hot-account-id", lambda d: d, max_retries=0)
        with pytest.raises(ValueError, match="max_retries must be at least 1"):
            store._store_if_absent("counter", "hot-account-id", {"n": 0}, max_retries=0)

        tries = 0

        def _always_lose(current: dict[str, Any]) -> dict[str, Any]:
            nonlocal tries
            tries += 1
            with maker() as rival:
                _CounterStore(rival)._store(
                    "counter", "hot-account-id", {"n": int(current["n"]) + 1}
                )
            return {**current, "n": int(current["n"]) + 1}

        with pytest.raises(ConcurrentMutationError) as err:
            store._mutate("counter", "hot-account-id", _always_lose, max_retries=3)
        assert tries == 3
        assert "3 attempts" in str(err.value)
        assert "hot-account-id" not in str(err.value)

    # Non-SQLite dialect (e.g. PostgreSQL) skips BEGIN IMMEDIATE and rolls back idle reads.
    rolled_back: list[bool] = []
    pg_store = _CounterStore()
    pg_store._db = cast(
        Session,
        SimpleNamespace(
            get_bind=lambda: SimpleNamespace(dialect=SimpleNamespace(name="postgresql")),
            in_transaction=lambda: True,
            new=set(),
            dirty=set(),
            deleted=set(),
            rollback=lambda: rolled_back.append(True),
        ),
    )
    assert pg_store._begin_immediate_if_sqlite() is False
    pg_store._release_clean_read_transaction()
    assert rolled_back == [True]


def test_store_if_absent_raises_on_persistent_conflict_delete_race(tmp_path: Path) -> None:
    """A rival repeatedly inserting and deleting across attempts exhausts ``_store_if_absent``."""
    db_path = tmp_path / "absent_exhaust.db"
    maker = _make_wal_sessionmaker(db_path)

    class _RacedStore(_CounterStore):
        def _insert_if_absent_db(
            self,
            entity_type: str,
            entity_id: str,
            data: dict[str, Any],
            user_id: str | None = None,
        ) -> bool:
            del entity_type, entity_id, data, user_id
            return False

    with maker() as session, pytest.raises(ConcurrentMutationError, match="2 attempts"):
        _RacedStore(session)._store_if_absent("singleton", "flicker", {"v": 1}, max_retries=2)


def test_sleep_store_bumps_version_and_detects_concurrent_update(tmp_path: Path) -> None:
    """``ORMSleepStore`` advances ``GenericStore.version`` and rejects stale updates."""
    db_path = tmp_path / "sleep_cas.db"
    maker = _make_wal_sessionmaker(db_path)
    with maker() as s1:
        sleep_store = ORMSleepStore(s1)
        created = sleep_store.start_sleep_session(target_stage="n3", owner="sleeper")
        sid = str(created["session_id"])
        updated = sleep_store.update_stage(sid, "n2", 20.0, owner="sleeper")
        assert updated is not None
        row = s1.query(GenericStore).filter_by(entity_id=sid).one()
        assert row.version == 2

        def _rival_mutate(record: dict[str, Any]) -> None:
            record["target_stage"] = "rem"
            with maker() as rival:
                rival_store = ORMSleepStore(rival)
                existing = rival_store.get_sleep_session(sid, owner="sleeper")
                assert existing is not None
                rival_store._store(
                    "sleep_session",
                    sid,
                    {**existing, "target_stage": "n1"},
                    user_id="sleeper",
                )

        with pytest.raises(SleepRecordConflict):
            sleep_store._mutate_session("sleep_session", sid, "sleeper", _rival_mutate)


# --- 2. UserStore WAL + busy_timeout multi-process test ----------------------


def test_user_store_enables_wal_busy_timeout_and_survives_two_processes(tmp_path: Path) -> None:
    """File-backed ``UserStore`` enables WAL/busy_timeout/FKs and handles concurrent writes."""
    auth_db = tmp_path / "auth.db"
    store = UserStore(auth_db)
    conn = store._get_conn()
    assert str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower() == "wal"
    assert int(conn.execute("PRAGMA busy_timeout").fetchone()[0]) >= 5000
    assert int(conn.execute("PRAGMA foreign_keys").fetchone()[0]) == 1

    ctx = mp.get_context("spawn")
    barrier = ctx.Barrier(2)
    queue: Any = ctx.Queue()
    per_worker = 4
    workers = [
        ctx.Process(
            target=_worker_user_store_signup,
            args=(str(auth_db), idx, per_worker, barrier, queue),
        )
        for idx in range(2)
    ]
    try:
        for proc in workers:
            proc.start()
        for proc in workers:
            proc.join(timeout=60)
            assert proc.exitcode == 0
    finally:
        _reap_spawned_processes(workers)

    outcomes = [queue.get(timeout=5) for _ in range(2)]
    assert all(item[0] == "ok" and item[1] == per_worker for item in outcomes)
    assert sum(1 for item in outcomes if item[2]) == 1
    assert store.get_by_email("shared-race@example.test") is not None


# --- 3. Multi-process shared rate-limit and daily-quota middleware tests -----


def test_two_processes_share_rate_limit_budget_through_create_app(tmp_path: Path) -> None:
    """Two worker processes enforce ONE shared per-IP and global auth rate budget."""
    counters_db = tmp_path / "counters.db"
    auth_db = tmp_path / "auth.db"
    app_db = tmp_path / "app.db"
    secret = "mp-shared-rate-limit-secret-key-0123456789"

    ctx = mp.get_context("spawn")
    barrier = ctx.Barrier(2)
    queue: Any = ctx.Queue()
    workers = [
        ctx.Process(
            target=_worker_shared_rate_limit,
            args=(
                str(counters_db),
                str(auth_db),
                str(app_db),
                secret,
                "198.51.100.10",
                4,
                barrier,
                queue,
            ),
        )
        for _ in range(2)
    ]
    try:
        for proc in workers:
            proc.start()
        for proc in workers:
            proc.join(timeout=60)
            assert proc.exitcode == 0
    finally:
        _reap_spawned_processes(workers)

    results = [queue.get(timeout=5) for _ in range(2)]
    assert all(item[0] == "ok" for item in results), results
    all_client_hits = results[0][1] + results[1][1]
    admitted = [s for s in all_client_hits if s[0] != 429]
    blocked_client = [s for s in all_client_hits if s[0] == 429]
    assert len(admitted) == 4
    assert len(blocked_client) == 4
    assert all(scope == "client" for _, scope in blocked_client)

    # A second client IP across two processes shares the remaining global budget (6 - 4 = 2).
    barrier2 = ctx.Barrier(2)
    queue2: Any = ctx.Queue()
    workers2 = [
        ctx.Process(
            target=_worker_shared_rate_limit,
            args=(
                str(counters_db),
                str(auth_db),
                str(app_db),
                secret,
                "198.51.100.20",
                3,
                barrier2,
                queue2,
            ),
        )
        for _ in range(2)
    ]
    try:
        for proc in workers2:
            proc.start()
        for proc in workers2:
            proc.join(timeout=60)
            assert proc.exitcode == 0
    finally:
        _reap_spawned_processes(workers2)

    results2 = [queue2.get(timeout=5) for _ in range(2)]
    assert all(item[0] == "ok" for item in results2), results2
    all_global_hits = results2[0][1] + results2[1][1]
    admitted2 = [s for s in all_global_hits if s[0] != 429]
    blocked_global = [s for s in all_global_hits if s[0] == 429]
    assert len(admitted2) == 2
    assert len(blocked_global) == 4
    assert all(scope == "global" for _, scope in blocked_global)


def test_two_processes_share_daily_quota_budget_through_create_app(tmp_path: Path) -> None:
    """Two worker processes enforce ONE shared daily request and resource quota per user."""
    counters_db = tmp_path / "quota_counters.db"
    auth_db = tmp_path / "auth_quota.db"
    app_db = tmp_path / "app_quota.db"
    secret = "mp-shared-quota-secret-key-0123456789"

    # Session resource quota = 3 across both workers (4 requests sent: 2 per worker).
    ctx = mp.get_context("spawn")
    barrier = ctx.Barrier(2)
    queue: Any = ctx.Queue()
    workers = [
        ctx.Process(
            target=_worker_shared_quota,
            args=(
                str(counters_db),
                str(auth_db),
                str(app_db),
                secret,
                "/api/v1/sessions/zzz-mp-check",
                2,
                barrier,
                queue,
            ),
        )
        for _ in range(2)
    ]
    try:
        for proc in workers:
            proc.start()
        for proc in workers:
            proc.join(timeout=60)
            assert proc.exitcode == 0
    finally:
        _reap_spawned_processes(workers)

    results = [queue.get(timeout=5) for _ in range(2)]
    assert all(item[0] == "ok" for item in results), results
    session_outcomes = results[0][1] + results[1][1]
    assert sum(1 for code, _ in session_outcomes if code == 404) == 3
    session_429 = [detail for code, detail in session_outcomes if code == 429]
    assert session_429 == ["Daily sessions quota exceeded"]

    # Total daily quota = 5; 4 already spent -> 1 more admitted across 2 workers.
    barrier2 = ctx.Barrier(2)
    queue2: Any = ctx.Queue()
    workers2 = [
        ctx.Process(
            target=_worker_shared_quota,
            args=(
                str(counters_db),
                str(auth_db),
                str(app_db),
                secret,
                "/api/v1/zzz-mp-total-check",
                2,
                barrier2,
                queue2,
            ),
        )
        for _ in range(2)
    ]
    try:
        for proc in workers2:
            proc.start()
        for proc in workers2:
            proc.join(timeout=60)
            assert proc.exitcode == 0
    finally:
        _reap_spawned_processes(workers2)

    results2 = [queue2.get(timeout=5) for _ in range(2)]
    assert all(item[0] == "ok" for item in results2), results2
    total_outcomes = results2[0][1] + results2[1][1]
    assert sum(1 for code, _ in total_outcomes if code == 404) == 1
    total_429 = [detail for code, detail in total_outcomes if code == 429]
    assert total_429 == ["Daily request quota exceeded"] * 3


def test_shared_counter_stores_window_rollover_memory_and_redis_lua(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """SQLite and Redis counter backends handle rollover, sweeps, rollback, and factory routing."""
    # 1. In-memory SQLite store: rollover, global limit, sweep, and quota reset.
    mem_store = SqliteSharedCounterStore(":memory:")
    d1 = mem_store.check_rate_limit(
        namespace="audio",
        client_key="198.51.100.1",
        limit=1,
        global_limit=None,
        window_seconds=60,
        now=1000.0,
    )
    assert d1.allowed is True and d1.remaining == 0 and d1.global_remaining is None
    d2 = mem_store.check_rate_limit(
        namespace="audio",
        client_key="198.51.100.1",
        limit=1,
        global_limit=None,
        window_seconds=60,
        now=1010.0,
    )
    assert d2.allowed is False and d2.limited_scope == "client" and d2.retry_after >= 50
    # Advance past window: expired hits prune and sweep runs.
    d3 = mem_store.check_rate_limit(
        namespace="audio",
        client_key="198.51.100.1",
        limit=2,
        global_limit=2,
        window_seconds=60,
        now=1070.0,
    )
    assert d3.allowed is True and d3.remaining == 1 and d3.global_remaining == 1
    # Second hit inside the same window skips sweep and consumes the global budget.
    d4 = mem_store.check_rate_limit(
        namespace="audio",
        client_key="198.51.100.2",
        limit=2,
        global_limit=2,
        window_seconds=60,
        now=1071.0,
    )
    assert d4.allowed is True and d4.remaining == 1 and d4.global_remaining == 0
    # Third hit from a distinct client hits global_limit refusal.
    d5 = mem_store.check_rate_limit(
        namespace="audio",
        client_key="198.51.100.3",
        limit=2,
        global_limit=2,
        window_seconds=60,
        now=1072.0,
    )
    assert d5.allowed is False and d5.limited_scope == "global" and d5.global_remaining == 0
    # Quota increment, continuation, rollover, and stale sweep.
    assert (
        mem_store.increment_quota(subject_key="u1", bucket="_total", window_seconds=60, now=100.0)
        == 1
    )
    assert (
        mem_store.increment_quota(subject_key="u1", bucket="_total", window_seconds=60, now=120.0)
        == 2
    )
    assert (
        mem_store.increment_quota(subject_key="u1", bucket="_total", window_seconds=60, now=200.0)
        == 1
    )
    assert (
        mem_store.increment_quota(subject_key="u2", bucket="_total", window_seconds=60, now=500.0)
        == 1
    )
    mem_store.close()

    # Rollback on DB failure keeps file-backed store clean.
    broken_store = SqliteSharedCounterStore(tmp_path / "broken_counters.db")
    conn = broken_store._get_conn()
    conn.execute("DROP TABLE rate_limit_hits")
    conn.execute("DROP TABLE quota_counters")
    conn.commit()
    with pytest.raises(sqlite3.OperationalError):
        broken_store.check_rate_limit(
            namespace="auth", client_key="1.2.3.4", limit=5, global_limit=None, window_seconds=60
        )
    with pytest.raises(sqlite3.OperationalError):
        broken_store.increment_quota(subject_key="u1", bucket="_total", window_seconds=60)
    broken_store.close()

    # 2. RedisSharedCounterStore via protocol-compatible eval client + factory routing.
    class _FakeRedisClient:
        def __init__(self) -> None:
            self.closed = False
            self.calls: list[tuple[int, tuple[Any, ...]]] = []
            self.quota: dict[str, int] = {}
            self.zsets: dict[str, list[float]] = {}

        def eval(self, script: str, numkeys: int, *keys_and_args: Any) -> Any:
            self.calls.append((numkeys, keys_and_args))
            if numkeys == 1:
                key = str(keys_and_args[0])
                self.quota[key] = self.quota.get(key, 0) + 1
                return self.quota[key]
            client_key, global_key = str(keys_and_args[0]), str(keys_and_args[1])
            now = float(keys_and_args[2])
            window = float(keys_and_args[3])
            client_limit = int(keys_and_args[4])
            global_limit = int(keys_and_args[5])
            cutoff = now - window
            c_hits = [t for t in self.zsets.get(client_key, []) if t > cutoff]
            if len(c_hits) >= client_limit:
                return [0, 0, -1, 10, "client"]
            g_hits = [t for t in self.zsets.get(global_key, []) if t > cutoff]
            if global_limit > 0 and len(g_hits) >= global_limit:
                return [0, client_limit - len(c_hits), 0, 12, "global"]
            c_hits.append(now)
            self.zsets[client_key] = c_hits
            g_rem = -1
            if global_limit > 0:
                g_hits.append(now)
                self.zsets[global_key] = g_hits
                g_rem = global_limit - len(g_hits)
            return [1, client_limit - len(c_hits), g_rem, 0, ""]

        def close(self) -> None:
            self.closed = True

    fake_redis = _FakeRedisClient()
    redis_store = RedisSharedCounterStore(client=fake_redis)
    r1 = redis_store.check_rate_limit(
        namespace="auth",
        client_key="1.1.1.1",
        limit=1,
        global_limit=2,
        window_seconds=60,
        now=100.0,
    )
    assert r1.allowed is True and r1.remaining == 0 and r1.global_remaining == 1
    r2 = redis_store.check_rate_limit(
        namespace="auth",
        client_key="1.1.1.1",
        limit=1,
        global_limit=2,
        window_seconds=60,
        now=101.0,
    )
    assert r2.allowed is False and r2.limited_scope == "client" and r2.global_remaining is None
    r3 = redis_store.check_rate_limit(
        namespace="auth",
        client_key="2.2.2.2",
        limit=5,
        global_limit=2,
        window_seconds=60,
        now=102.0,
    )
    assert r3.allowed is True and r3.global_remaining == 0
    r4 = redis_store.check_rate_limit(
        namespace="auth",
        client_key="3.3.3.3",
        limit=5,
        global_limit=2,
        window_seconds=60,
        now=103.0,
    )
    assert r4.allowed is False and r4.limited_scope == "global"
    assert redis_store.increment_quota(subject_key="u1", bucket="_total", window_seconds=86400) == 1
    assert redis_store.increment_quota(subject_key="u1", bucket="_total", window_seconds=86400) == 2
    redis_store.close()
    assert fake_redis.closed is True

    with pytest.raises(ValueError, match="requires either redis_url or client"):
        RedisSharedCounterStore()

    # Factory routing and config helpers.
    assert create_shared_counter_store() is None
    sqlite_created = create_shared_counter_store(db_path=str(tmp_path / "factory.db"))
    assert isinstance(sqlite_created, SqliteSharedCounterStore)
    sqlite_created.close()

    real_import = importlib.import_module
    monkeypatch.setattr(
        importlib,
        "import_module",
        lambda name: (
            SimpleNamespace(Redis=SimpleNamespace(from_url=lambda _url, **_kw: _FakeRedisClient()))
            if name == "redis"
            else real_import(name)
        ),
    )
    redis_created = create_shared_counter_store(redis_url="redis://localhost:6379/0")
    assert isinstance(redis_created, RedisSharedCounterStore)
    redis_created.close()

    def _missing_redis(name: str) -> Any:
        if name == "redis":
            raise ImportError("no redis")
        return real_import(name)

    monkeypatch.setattr(importlib, "import_module", _missing_redis)
    with pytest.raises(RuntimeError, match="optional 'redis' package"):
        create_shared_counter_store(redis_url="redis://localhost:6379/0")

    monkeypatch.setenv("FLUCTARA_SHARED_COUNTERS_DB_PATH", str(tmp_path / "cfg_counters.db"))
    monkeypatch.setenv("FLUCTARA_CLOSEDLOOP_STATE_DB_PATH", str(tmp_path / "cfg_cl.db"))
    loaded_cfg = fluctara_config.load_config()
    assert loaded_cfg.shared_counters_db_path == str(tmp_path / "cfg_counters.db")
    assert loaded_cfg.closedloop_state_db_path == str(tmp_path / "cfg_cl.db")


# --- 4. Multi-process closed-loop state mirror & sealing tests ---------------


def test_two_processes_share_closedloop_status_history_stop_and_biometric_erasure(
    tmp_path: Path,
) -> None:
    """REST status/history/stop and biometric withdrawal agree across two worker processes."""
    mirror_db = tmp_path / "closedloop_state.db"
    app_db = tmp_path / "cl_app.db"
    auth_db = tmp_path / "cl_auth.db"
    secret = "mp-closedloop-auth-secret-0123456789"
    phi_key = "test-multiprocess-closedloop-key"

    ctx = mp.get_context("spawn")
    ready_event = ctx.Event()
    stopped_event = ctx.Event()
    erased_event = ctx.Event()
    driver_q: Any = ctx.Queue()
    observer_q: Any = ctx.Queue()

    driver = ctx.Process(
        target=_worker_closedloop_driver,
        args=(str(mirror_db), secret, phi_key, ready_event, stopped_event, erased_event, driver_q),
    )
    observer = ctx.Process(
        target=_worker_closedloop_observer,
        args=(
            str(mirror_db),
            str(app_db),
            str(auth_db),
            secret,
            phi_key,
            ready_event,
            stopped_event,
            erased_event,
            observer_q,
        ),
    )
    try:
        driver.start()
        observer.start()

        # While running (after ready_event), verify sealed-at-rest payload on disk.
        assert ready_event.wait(timeout=30)
        with closing(sqlite3.connect(mirror_db)) as conn:
            raw_rows = conn.execute(
                "SELECT account_id, payload_json FROM closedloop_state"
            ).fetchall()
        # Only the real loop is mirrored (demo loop never writes) and payload is AES-GCM sealed.
        assert len(raw_rows) == 1
        assert raw_rows[0][0] == "alice-mp"
        assert str(raw_rows[0][1]).startswith("phi1:")
        assert "mp-step" not in str(raw_rows[0][1])

        driver.join(timeout=60)
        observer.join(timeout=60)
        assert driver.exitcode == 0
        assert observer.exitcode == 0
    finally:
        _reap_spawned_processes((driver, observer))

    driver_res = driver_q.get(timeout=5)
    observer_res = observer_q.get(timeout=5)
    assert driver_res[0] == "ok", driver_res
    assert observer_res[0] == "ok", observer_res

    d_data = driver_res[1]
    o_data = observer_res[1]
    # Process B observed Process A's live running state and both adaptation events repeatedly.
    assert o_data["status_running"]["running"] is True
    assert o_data["status_running"]["adaptation_count"] == 2
    assert o_data["status_repeat"]["running"] is True
    assert o_data["status_repeat"]["adaptation_count"] == 2
    assert len(o_data["history_running"]["events"]) == 2
    # Process B stop flipped running=False while preserving recorded adaptation history.
    assert o_data["stop_resp"] == {"status": "stopped"}
    assert o_data["status_stopped"]["running"] is False
    assert o_data["status_stopped"]["adaptation_count"] == 2
    assert len(o_data["history_stopped"]["events"]) == 2
    # Process A honoured Process B's stop and refused a 3rd adaptation event.
    assert d_data["after_stop_event"] is None
    assert d_data["after_stop_status"]["running"] is False
    assert d_data["after_stop_status"]["adaptation_count"] == 2
    # Process B biometric erasure returned 1, then 0, and cleared Process A's loop cleanly.
    assert o_data["erased_count"] == 1
    assert o_data["erased_again"] == 0
    assert d_data["after_erase_event"] is None
    assert d_data["after_erase_status"]["running"] is False
    assert d_data["after_erase_status"]["adaptation_count"] == 0
    assert d_data["after_erase_history"] == []


def test_closedloop_state_mirror_edges_sealing_and_provider_lifecycle(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify in-memory mirror, fail-closed sealing, sensor sync, and provider switching."""
    reset_coordinators()
    monkeypatch.delenv("FLUCTARA_PRODUCTION", raising=False)
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("FLUCTARA_CLOSEDLOOP_STATE_DB_PATH", raising=False)
    assert get_state_mirror() is None

    # In-memory mirror round-trip + request_stop on an absent account.
    mem_mirror = ClosedLoopStateMirror(":memory:")
    assert mem_mirror.db_path == ":memory:"
    assert mem_mirror.load("nobody") is None
    assert mem_mirror.delete("nobody") is False
    rev = mem_mirror.request_stop("fresh-stop", {"running": True, "adaptation_count": 0})
    assert rev.committed is True and rev.revision == 1 and rev.running is False
    snap = mem_mirror.load("fresh-stop")
    assert snap is not None and snap.running is False and snap.history == []

    # set_state_mirror attaches to real coordinators across status, history, and frames.
    set_state_mirror(mem_mirror)
    assert get_state_mirror() is mem_mirror
    coord = get_coordinator("edge-user")
    # Before start: mirror has no row -> returns local status and empty history.
    assert coord.status()["running"] is False
    assert coord.history(5) == []
    # Calling get_coordinator again keeps the same mirror without resetting revision.
    assert get_coordinator("edge-user") is coord
    coord.attach_kuramoto(None)
    coord.unplug_sensor_stream("missing-stream")
    # Ingesting an admitted frame and a sequence-gap refused frame mirrors receipts/streams.
    factory = SignalFrameFactory(
        stream_id="eeg-0",
        source_id="eeg-0",
        source_kind="test.replay",
        channels=[SignalChannel("C3", "eeg.potential", "uV")],
        sample_rate_hz=8,
        epoch_id="ep-1",
        simulated=True,
        authorization_refs=[
            AuthorizationReference(
                authority_id="test-consent",
                purpose_id="test",
                basis="consent",
                policy_version="v1",
            )
        ],
    )
    coord.ingest_sensor_frame(factory.build([[0.1, 0.2]], ticks=100, sequence=1))
    coord.ingest_sensor_frame(factory.build([[0.3, 0.4]], ticks=200, sequence=5))
    assert coord.status()["trust_receipt_count"] == 2
    # Erase through mirror directly -> next history() and status() clear local state.
    mem_mirror.delete("edge-user")
    assert coord.history(5) == []
    assert coord.status()["running"] is False
    set_state_mirror(None)
    mem_mirror.close()

    # Env-configured path switching and unset cleanup.
    path1 = tmp_path / "cl_1.db"
    path2 = tmp_path / "cl_2.db"
    monkeypatch.setenv("FLUCTARA_CLOSEDLOOP_STATE_DB_PATH", str(path1))
    m1 = get_state_mirror()
    assert m1 is not None and m1.db_path == str(path1)
    assert get_state_mirror() is m1
    monkeypatch.setenv("FLUCTARA_CLOSEDLOOP_STATE_DB_PATH", str(path2))
    m2 = get_state_mirror()
    assert m2 is not None and m2.db_path == str(path2) and m2 is not m1
    monkeypatch.delenv("FLUCTARA_CLOSEDLOOP_STATE_DB_PATH", raising=False)
    assert get_state_mirror() is None

    # Production without FLUCTARA_PHI_ENCRYPTION_KEY fails closed on mirror writes.
    monkeypatch.setenv("FLUCTARA_PRODUCTION", "true")
    monkeypatch.delenv("FLUCTARA_PHI_ENCRYPTION_KEY", raising=False)
    prod_mirror = ClosedLoopStateMirror(tmp_path / "cl_prod.db")
    with pytest.raises(PHISealKeyUnset):
        prod_mirror.publish("u-prod", {"running": True}, [])
    prod_mirror.close()

    # Rollback on DB corruption in publish/request_stop/delete.
    monkeypatch.delenv("FLUCTARA_PRODUCTION", raising=False)
    broken = ClosedLoopStateMirror(tmp_path / "cl_broken.db")
    bconn = broken._get_conn()
    bconn.execute("DROP TABLE closedloop_state")
    bconn.commit()
    with pytest.raises(sqlite3.OperationalError):
        broken.publish("u", {"running": True}, [])
    with pytest.raises(sqlite3.OperationalError):
        broken.request_stop("u", {"running": False})
    with pytest.raises(sqlite3.OperationalError):
        broken.delete("u")
    broken.close()
    reset_coordinators()


def test_init_sqlite_wal_retries_locked_db_handles_existing_wal_and_rolls_back_bad_ddl(
    tmp_path: Path,
) -> None:
    """``init_sqlite_wal`` retries transient locks, handles existing WAL, and rolls back bad DDL."""
    db_path = tmp_path / "wal_helper.db"
    # First init switches to WAL; second init observes mode == "wal" already.
    with closing(sqlite3.connect(db_path, timeout=5.0)) as conn:
        init_sqlite_wal(
            conn,
            enable_foreign_keys=True,
            synchronous_normal=True,
            ddl=("CREATE TABLE IF NOT EXISTS sample (id INTEGER PRIMARY KEY)",),
        )
        init_sqlite_wal(conn, synchronous_normal=True)

    # Non-locked OperationalError (invalid DDL syntax) rolls back and re-raises immediately.
    with (
        closing(sqlite3.connect(db_path, timeout=5.0)) as conn,
        pytest.raises(sqlite3.OperationalError),
    ):
        init_sqlite_wal(conn, ddl=("CREATE TABLE broken (",), max_retries=3)

    # Transient exclusive lock held by another connection: retries and succeeds on release.
    holder = sqlite3.connect(db_path, timeout=5.0, isolation_level=None, check_same_thread=False)
    holder.execute("BEGIN EXCLUSIVE")
    try:
        with (
            closing(sqlite3.connect(db_path, timeout=0.01)) as blocked,
            pytest.raises(sqlite3.OperationalError, match="locked"),
        ):
            init_sqlite_wal(
                blocked,
                busy_timeout_ms=1,
                ddl=("CREATE TABLE IF NOT EXISTS blocked_t (id INTEGER PRIMARY KEY)",),
                max_retries=2,
            )

        def _release_soon() -> None:
            time.sleep(0.025)
            holder.execute("COMMIT")

        releaser = threading.Thread(target=_release_soon)
        releaser.start()
        with closing(sqlite3.connect(db_path, timeout=0.01)) as waiter:
            init_sqlite_wal(
                waiter,
                busy_timeout_ms=1,
                ddl=("CREATE TABLE IF NOT EXISTS retried_t (id INTEGER PRIMARY KEY)",),
                max_retries=15,
            )
        releaser.join(timeout=5)
    finally:
        holder.close()


def test_shared_counters_middleware_and_server_lifespan_in_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exercise shared RateLimiter, QuotaManager, and app lifespan cleanup in-process."""
    secret = "inproc-shared-counters-secret-0123456789"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(tmp_path / "auth.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_SECRET", secret)
    monkeypatch.setenv("FLUCTARA_SHARED_COUNTERS_DB_PATH", str(tmp_path / "counters.db"))
    monkeypatch.setenv("FLUCTARA_AUTH_RATE_LIMIT_REQUESTS", "1")
    monkeypatch.setenv("FLUCTARA_AUTH_GLOBAL_RATE_LIMIT_REQUESTS", "2")
    monkeypatch.setenv("FLUCTARA_TRUSTED_PROXIES", "testclient")
    monkeypatch.delenv("FLUCTARA_DEV_MODE", raising=False)
    monkeypatch.setitem(qm.TIER_QUOTAS, "free", 6)

    app = create_app()
    assert app.state.shared_counters is not None
    with TestClient(app) as client:
        # Per-client limit (1) + global limit (2) on auth routes.
        r1 = client.post(
            "/api/v1/auth/login",
            json={"email": "a@example.test", "password": "x"},
            headers={"X-Forwarded-For": "203.0.113.1"},
        )
        assert r1.status_code != 429
        assert r1.headers["X-RateLimit-Limit"] == "1"
        assert r1.headers["X-RateLimit-Remaining"] == "0"
        assert r1.headers["X-RateLimit-Global-Limit"] == "2"
        assert r1.headers["X-RateLimit-Global-Remaining"] == "1"

        r2 = client.post(
            "/api/v1/auth/login",
            json={"email": "a@example.test", "password": "x"},
            headers={"X-Forwarded-For": "203.0.113.1"},
        )
        assert r2.status_code == 429
        assert r2.headers["X-RateLimit-Scope"] == "client"

        # Second IP spends the last global slot, third IP trips global 429.
        r3 = client.post(
            "/api/v1/auth/login",
            json={"email": "b@example.test", "password": "x"},
            headers={"X-Forwarded-For": "203.0.113.2"},
        )
        assert r3.status_code != 429
        assert r3.headers["X-RateLimit-Global-Remaining"] == "0"

        r4 = client.post(
            "/api/v1/auth/login",
            json={"email": "c@example.test", "password": "x"},
            headers={"X-Forwarded-For": "203.0.113.3"},
        )
        assert r4.status_code == 429
        assert r4.headers["X-RateLimit-Scope"] == "global"

        # Route with no global limit (audio limiter) exercises non-global shared headers.
        token = create_token("inproc-user", secret)
        audio_resp = client.get(
            "/api/v1/audio/zzz-not-found",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert audio_resp.status_code == 404
        assert audio_resp.headers["X-RateLimit-Limit"] == "30"
        assert "X-RateLimit-Global-Limit" not in audio_resp.headers

    # Lifespan shutdown closed and detached app.state.shared_counters.
    assert not hasattr(app.state, "shared_counters")

    # Without shared counters configured, lifespan shutdown skips counter cleanup cleanly.
    monkeypatch.delenv("FLUCTARA_SHARED_COUNTERS_DB_PATH", raising=False)
    default_app = create_app()
    assert default_app.state.shared_counters is None
    with TestClient(default_app):
        pass


def test_closedloop_mirror_two_coordinators_and_sealing_in_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two coordinators sharing one sealed mirror agree on status, history, stop, and erasure."""
    reset_coordinators()
    mirror_db = tmp_path / "cl_inproc.db"
    monkeypatch.setenv("FLUCTARA_CLOSEDLOOP_STATE_DB_PATH", str(mirror_db))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "inproc-phi-secret-key")
    monkeypatch.delenv("FLUCTARA_PRODUCTION", raising=False)

    coord_a = get_coordinator("inproc-alice")
    mirror = get_state_mirror()
    assert mirror is not None
    # Ingest before first start (mirror has no row and last_rev == 0) returns None cleanly.
    assert coord_a.on_data({"eeg_channels": [[0.0]]}) is None
    coord_a.configure(loop_engine=_DeterministicLoopEngine())
    coord_a.start()
    event_1 = coord_a.on_data({"eeg_channels": [[0.1]]})
    assert event_1 is not None

    # Demo coordinator stays unmirrored.
    demo = get_demo_coordinator("inproc-alice")
    demo.start()
    assert demo.is_running is True

    # Coordinator B simulates another worker sharing the same sealed mirror.
    coord_b = ClosedLoopCoordinator()
    coord_b.attach_state_mirror(mirror, "inproc-alice")
    assert coord_b.status()["running"] is True
    assert coord_b.status()["adaptation_count"] == 1
    assert len(coord_b.history(10)) == 1

    # Coordinator B stops the loop (updating an existing row while preserving history).
    coord_b.stop()
    assert coord_b.status()["running"] is False
    assert coord_b.status()["adaptation_count"] == 1
    # Coordinator A honours the remote stop on its next ingest.
    assert coord_a.on_data({"eeg_channels": [[0.2]]}) is None
    assert coord_a.status()["running"] is False

    # Restart, erase remotely, verify on_data() resets local state.
    coord_a.start()
    assert coord_a.on_data({"eeg_channels": [[0.3]]}) is not None
    assert mirror.delete("inproc-alice") is True
    assert coord_a.on_data({"eeg_channels": [[0.4]]}) is None

    # Restart, erase remotely, verify status() resets local state.
    coord_a.start()
    assert mirror.delete("inproc-alice") is True
    assert coord_a.status()["running"] is False

    # forget_coordinator stops local + deletes mirror, and reset_coordinators closes env mirror.
    coord_a.start()
    assert forget_coordinator("inproc-alice", cast(Session, None)) == 1
    assert forget_coordinator("inproc-alice", cast(Session, None)) == 0
    reset_coordinators()


def test_closedloop_inflight_publish_fenced_against_remote_stop_and_withdrawal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Fence in-flight publish against remote stop and withdrawal with safety before commands.

    Uses two independent SQLite mirror connections and two coordinators with a real
    synchronisation barrier right at the entry of Worker A's SQLite publication path:
    1. In-flight ``unplug_sensor_stream`` paused before publish cannot undo Worker B's remote stop.
    2. In-flight ``on_data`` with an adaptation rule paused before publish is fenced out by
       Worker B's remote stop BEFORE applying any frequency adjustment or appending history.
    3. In-flight ``on_data`` and ``unplug_sensor_stream`` paused before publish, plus an idle
       third worker, cannot recreate or mutate state once Worker B records a biometric
       withdrawal barrier (payload cleared at rest, safety decision made before commands).
    """
    import threading

    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "barrier-phi-secret-key")
    monkeypatch.delenv("FLUCTARA_PRODUCTION", raising=False)

    mirror_db = tmp_path / "cl_barrier.db"
    mirror_a = ClosedLoopStateMirror(mirror_db)
    mirror_b = ClosedLoopStateMirror(mirror_db)
    mirror_c = ClosedLoopStateMirror(mirror_db)

    class _StepFrequencyLoop:
        def evaluate_rules(self, _vector: list[float], _elapsed: float) -> list[dict[str, Any]]:
            return [
                {"rule_name": "step_up", "param_index": 0, "adjustment": 0.5, "confidence": 1.0}
            ]

    try:
        coord_a = ClosedLoopCoordinator(base_frequency=10.0)
        coord_a.configure(loop_engine=_StepFrequencyLoop())
        coord_a.attach_state_mirror(mirror_a, "alice-barrier")

        coord_b = ClosedLoopCoordinator(base_frequency=10.0)
        coord_b.attach_state_mirror(mirror_b, "alice-barrier")

        coord_c = ClosedLoopCoordinator(base_frequency=10.0)
        coord_c.attach_state_mirror(mirror_c, "alice-barrier")

        # --- Phase 1: in-flight unplug_sensor_stream vs remote stop ---
        coord_a.start()
        snap_started = mirror_b.load("alice-barrier")
        assert snap_started is not None
        assert snap_started.running is True
        assert snap_started.revision == 1
        assert snap_started.command_generation == 1

        orig_publish_a = mirror_a.publish
        entered = threading.Event()
        release = threading.Event()

        def _paused_publish(*args: Any, **kwargs: Any) -> Any:
            entered.set()
            assert release.wait(timeout=10.0), "barrier release timed out"
            return orig_publish_a(*args, **kwargs)

        monkeypatch.setattr(mirror_a, "publish", _paused_publish)
        unplug_done = threading.Event()
        unplug_err: list[BaseException] = []

        def _run_unplug() -> None:
            try:
                coord_a.unplug_sensor_stream("eeg-stream-1")
            except BaseException as exc:
                unplug_err.append(exc)
            finally:
                unplug_done.set()

        t_unplug = threading.Thread(target=_run_unplug, daemon=True)
        t_unplug.start()
        assert entered.wait(timeout=10.0), "Worker A never entered publish"

        coord_b.stop()
        snap_stopped = mirror_b.load("alice-barrier")
        assert snap_stopped is not None
        assert snap_stopped.running is False
        assert snap_stopped.revision == 2
        assert snap_stopped.command_generation == 2

        release.set()
        assert unplug_done.wait(timeout=10.0)
        assert not unplug_err
        t_unplug.join(timeout=5.0)

        snap_after_unplug = mirror_b.load("alice-barrier")
        assert snap_after_unplug is not None
        assert snap_after_unplug.running is False
        assert snap_after_unplug.revision == 2
        assert snap_after_unplug.command_generation == 2
        assert coord_a.is_running is False
        assert coord_a.on_data({"eeg_channels": [[0.1]]}) is None

        # --- Phase 2: in-flight adaptation command vs remote stop (safety before command) ---
        monkeypatch.setattr(mirror_a, "publish", orig_publish_a)
        coord_a.start()
        assert coord_a.status()["target_frequency"] == 10.0
        snap_restart = mirror_b.load("alice-barrier")
        assert snap_restart is not None and snap_restart.revision == 3

        entered.clear()
        release.clear()
        monkeypatch.setattr(mirror_a, "publish", _paused_publish)
        data_results: list[dict[str, Any] | None] = []
        data_done = threading.Event()

        def _run_on_data() -> None:
            try:
                data_results.append(coord_a.on_data({"eeg_channels": [[0.2]]}))
            finally:
                data_done.set()

        t_data = threading.Thread(target=_run_on_data, daemon=True)
        t_data.start()
        assert entered.wait(timeout=10.0), "Worker A on_data never reached fenced publish"

        coord_b.stop()
        snap_stopped_2 = mirror_b.load("alice-barrier")
        assert snap_stopped_2 is not None
        assert snap_stopped_2.running is False
        assert snap_stopped_2.revision == 4

        release.set()
        assert data_done.wait(timeout=10.0)
        t_data.join(timeout=5.0)
        assert data_results == [None]
        assert coord_a.is_running is False
        assert coord_a._local_status_unlocked()["target_frequency"] == 10.0
        assert coord_a._local_status_unlocked()["frequency_adjustment_count"] == 0
        assert coord_a.history(10) == []
        snap_post_stop = mirror_b.load("alice-barrier")
        assert snap_post_stop is not None
        assert snap_post_stop.running is False
        assert snap_post_stop.revision == 4

        # --- Phase 3: in-flight command + unplug + idle worker vs biometric withdrawal barrier ---
        monkeypatch.setattr(mirror_a, "publish", orig_publish_a)
        coord_a.start()
        valid_event = coord_a.on_data({"eeg_channels": [[0.3]]})
        assert valid_event is not None
        assert valid_event["action"] == "adjust_frequency:10.5"
        assert coord_a._local_status_unlocked()["target_frequency"] == 10.5

        entered.clear()
        release.clear()
        monkeypatch.setattr(mirror_a, "publish", _paused_publish)
        data_results_w: list[dict[str, Any] | None] = []
        data_done_w = threading.Event()

        def _run_on_data_withdraw() -> None:
            try:
                data_results_w.append(coord_a.on_data({"eeg_channels": [[0.4]]}))
            finally:
                data_done_w.set()

        t_data_w = threading.Thread(target=_run_on_data_withdraw, daemon=True)
        t_data_w.start()
        assert entered.wait(timeout=10.0)

        assert mirror_b.delete("alice-barrier") is True
        assert mirror_b.load("alice-barrier") is None

        release.set()
        assert data_done_w.wait(timeout=10.0)
        t_data_w.join(timeout=5.0)
        assert data_results_w == [None]
        assert coord_a.is_running is False
        assert coord_a.history(10) == []
        # The prior committed delta is also derived from the withdrawn readings.
        assert coord_a.status()["target_frequency"] == 10.0
        assert coord_a.status()["frequency_adjustment_count"] == 0

        # Neither Worker A nor an idle Worker C (revision 0) can recreate the withdrawn record.
        monkeypatch.setattr(mirror_a, "publish", orig_publish_a)
        coord_a.unplug_sensor_stream("eeg-stream-1")
        coord_c.unplug_sensor_stream("eeg-stream-2")
        assert coord_a.on_data({"eeg_channels": [[0.5]]}) is None
        assert mirror_b.load("alice-barrier") is None

        raw_conn = sqlite3.connect(str(mirror_db))
        try:
            row = raw_conn.execute(
                "SELECT running, withdrawn, payload_json FROM closedloop_state "
                "WHERE account_id = ?",
                ("alice-barrier",),
            ).fetchone()
            assert row is not None
            assert row[0] == 0
            assert row[1] == 1
            assert row[2] == ""
        finally:
            raw_conn.close()

        stop_after_withdraw = mirror_b.request_stop("alice-barrier", {"running": False})
        assert stop_after_withdraw.withdrawn is True
        assert mirror_b.load("alice-barrier") is None
        assert mirror_b.delete("alice-barrier") is False
    finally:
        mirror_a.close()
        mirror_b.close()
        mirror_c.close()


def _worker_post_publish_stop_race(
    db_path: str,
    account_id: str,
    published_evt: Any,
    release_evt: Any,
    result_queue: Any,
) -> None:
    """Worker 1: commits proposal SQLite row, pauses post-commit, then attempts local apply."""

    class _StepRuleLoop:
        def evaluate_rules(self, _vector: list[float], _elapsed: float) -> list[dict[str, Any]]:
            return [
                {"rule_name": "step_up", "param_index": 0, "adjustment": 0.5, "confidence": 1.0}
            ]

    class _HoldingMirror(ClosedLoopStateMirror):
        def publish(self, *args: Any, **kwargs: Any) -> Any:
            outcome = super().publish(*args, **kwargs)
            if outcome.committed:
                published_evt.set()
                release_evt.wait(timeout=10.0)
            return outcome

    mirror = _HoldingMirror(db_path)
    try:
        coord = ClosedLoopCoordinator(base_frequency=10.0)
        coord.configure(loop_engine=_StepRuleLoop())
        coord.attach_state_mirror(mirror, account_id)
        coord.start()
        ev = coord.on_data({"eeg_channels": [[0.2]]})
        status = coord.status()
        local_status = coord._local_status_unlocked()
        result_queue.put(
            {
                "event_returned": ev is not None,
                "running": bool(status["running"]),
                "local_running": bool(coord.is_running),
                "adaptation_count": int(local_status["adaptation_count"]),
                "target_frequency": float(local_status["target_frequency"]),
            }
        )
    finally:
        mirror.close()


def _worker_commit_stop_after_publish(
    db_path: str,
    account_id: str,
    published_evt: Any,
    release_evt: Any,
    stop_queue: Any,
) -> None:
    """Worker 2: waits until Worker 1's SQLite commit returns, then commits real Stop."""
    from fluctara.closedloop.coordinator import ClosedLoopCoordinator
    from fluctara.closedloop.state_mirror import ClosedLoopStateMirror

    assert published_evt.wait(timeout=10.0)
    mirror = ClosedLoopStateMirror(db_path)
    try:
        coord2 = ClosedLoopCoordinator()
        coord2.attach_state_mirror(mirror, account_id)
        coord2.stop()
        snap, barrier = mirror.load_state(account_id)
        stop_queue.put(
            {
                "running": False if barrier is None else barrier.running,
                "command_generation": 0 if barrier is None else barrier.command_generation,
                "snap_running": False if snap is None else snap.running,
            }
        )
    finally:
        release_evt.set()
        mirror.close()


def test_two_processes_post_publish_stop_blocks_local_command_application(tmp_path: Path) -> None:
    """A Stop committed between SQL publish and local apply suppresses the adaptation."""
    import multiprocessing

    ctx = multiprocessing.get_context("spawn")
    db_path = str(tmp_path / "post_publish_stop_race.db")
    account_id = "acct-post-publish-stop"
    published_evt = ctx.Event()
    release_evt = ctx.Event()
    result_queue: Any = ctx.Queue()
    stop_queue: Any = ctx.Queue()

    p1 = ctx.Process(
        target=_worker_post_publish_stop_race,
        args=(db_path, account_id, published_evt, release_evt, result_queue),
    )
    p2 = ctx.Process(
        target=_worker_commit_stop_after_publish,
        args=(db_path, account_id, published_evt, release_evt, stop_queue),
    )
    try:
        p1.start()
        p2.start()
        p1.join(timeout=20.0)
        p2.join(timeout=20.0)
        assert p1.exitcode == 0, f"worker 1 exited {p1.exitcode}"
        assert p2.exitcode == 0, f"worker 2 exited {p2.exitcode}"
    finally:
        _reap_spawned_processes((p1, p2))

    stop_res = stop_queue.get(timeout=5.0)
    w1_res = result_queue.get(timeout=5.0)
    assert stop_res["running"] is False
    assert stop_res["snap_running"] is False
    assert stop_res["command_generation"] >= 2
    assert w1_res["event_returned"] is False, f"post-stop adaptation leaked: {w1_res}"
    assert w1_res["running"] is False, f"worker 1 stayed running after stop: {w1_res}"
    assert w1_res["adaptation_count"] == 0
    assert w1_res["target_frequency"] == pytest.approx(10.0)


def test_ws_remote_stop_before_dispatch_suppresses_frequency_update(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A remote OS-process stop in the post-apply/pre-dispatch window blocks frequency_update."""
    from fastapi.testclient import TestClient

    from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
    from fluctara.closedloop import provider as cl_provider
    from fluctara.platform.auth import create_token
    from fluctara.privacy.registry import notice_version_for
    from fluctara.server import _AUTH_SECRET, create_app
    from fluctara.ws import closedloop as ws_cl

    mirror_db = tmp_path / "closedloop_ws_pre.sqlite"
    auth_db = tmp_path / "auth_ws_pre.sqlite"
    monkeypatch.setenv("FLUCTARA_CLOSEDLOOP_STATE_DB_PATH", str(mirror_db))
    monkeypatch.setenv("FLUCTARA_DATABASE_URL", sqlite_url_for_path(auth_db))
    cl_provider.reset_coordinators()
    reset_rights_store()

    try:
        app = create_app()
        user_id = "ws-pre-dispatch-user"
        token = create_token(user_id, _AUTH_SECRET)
        get_rights_store().record_grant(
            user_id,
            "PUR-BIOMETRIC",
            notice_version_for("PUR-BIOMETRIC"),
            granted=True,
            decision_code="test.granted",
        )

        # Wrap ws._send_frequency_update to execute a real remote OS-process Stop
        # after local application (on_data) and adaptation send, before frequency dispatch.
        orig_send_freq = ws_cl._send_frequency_update
        stop_triggered = False

        async def _send_freq_with_remote_stop(
            ws: Any,
            event: dict[str, Any],
            coord: ClosedLoopCoordinator | None = None,
            *,
            include_generation: bool = False,
        ) -> bool:
            nonlocal stop_triggered
            if not stop_triggered and str(event.get("action", "")).startswith("adjust_frequency:"):
                stop_triggered = True
                # Execute a real separate OS process calling ClosedLoopCoordinator.stop().
                proc = subprocess.run(
                    [
                        sys.executable,
                        "-c",
                        (
                            "from fluctara.closedloop.coordinator import ClosedLoopCoordinator; "
                            "from fluctara.closedloop.state_mirror import ClosedLoopStateMirror; "
                            f"m = ClosedLoopStateMirror({str(mirror_db)!r}); "
                            "c = ClosedLoopCoordinator(); "
                            f"c.attach_state_mirror(m, {user_id!r}); "
                            "c.stop(); "
                            f"_, b = m.load_state({user_id!r}); "
                            "assert b is not None and not b.running"
                        ),
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                )
                assert proc.returncode == 0
            return await orig_send_freq(ws, event, coord, include_generation=include_generation)

        monkeypatch.setattr(ws_cl, "_send_frequency_update", _send_freq_with_remote_stop)

        client = TestClient(app)
        with client.websocket_connect(f"/ws/closedloop?token={token}") as ws:
            ws.send_json({"action": "start", "command_generation": True})
            started = ws.receive_json()
            assert started["type"] == "started"
            start_gen = started["command_generation"]
            assert isinstance(start_gen, int) and start_gen >= 1

            eeg = [[0.01 * ((i % 17) - 8) for i in range(300)]]
            rr_stream = [
                760.0,
                1080.0,
                720.0,
                1100.0,
                690.0,
                1010.0,
                880.0,
                940.0,
                700.0,
                1120.0,
            ]
            received_types: list[str] = []
            stopped_frame: dict[str, Any] | None = None
            for rr in rr_stream:
                ws.send_json(
                    {
                        "action": "ingest",
                        "data": {"hr_rr_ms": rr, "eeg_channels": eeg},
                    }
                )
                first = ws.receive_json()
                received_types.append(first["type"])
                if first["type"] == "adaptation" and str(
                    first["event"].get("action", "")
                ).startswith("adjust_frequency:"):
                    follow = ws.receive_json()
                    received_types.append(follow["type"])
                    if follow["type"] == "stopped":
                        stopped_frame = follow
                        break
                elif first["type"] == "stopped":
                    stopped_frame = first
                    break

            assert stop_triggered, "adaptation with frequency adjustment did not trigger"
            assert "frequency_update" not in received_types
            assert stopped_frame is not None
            assert stopped_frame["suppressed_generation"] == start_gen
            assert stopped_frame["command_generation"] > start_gen
    finally:
        cl_provider.reset_coordinators()
        reset_rights_store()


def test_ws_remote_stop_during_frequency_send_revokes_and_rejects_stale_ack(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A remote OS-process stop during ws.send_json emits immediate revocation and rejects ack."""
    from fastapi.testclient import TestClient

    from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
    from fluctara.closedloop import provider as cl_provider
    from fluctara.platform.auth import create_token
    from fluctara.privacy.registry import notice_version_for
    from fluctara.server import _AUTH_SECRET, create_app

    mirror_db = tmp_path / "closedloop_ws_inflight.sqlite"
    auth_db = tmp_path / "auth_ws_inflight.sqlite"
    monkeypatch.setenv("FLUCTARA_CLOSEDLOOP_STATE_DB_PATH", str(mirror_db))
    monkeypatch.setenv("FLUCTARA_DATABASE_URL", sqlite_url_for_path(auth_db))
    cl_provider.reset_coordinators()
    reset_rights_store()

    try:
        app = create_app()
        user_id = "ws-inflight-stop-user"
        token = create_token(user_id, _AUTH_SECRET)
        get_rights_store().record_grant(
            user_id,
            "PUR-BIOMETRIC",
            notice_version_for("PUR-BIOMETRIC"),
            granted=True,
            decision_code="test.granted",
        )

        from starlette.websockets import WebSocket as StarletteWebSocket

        orig_send_json = StarletteWebSocket.send_json
        stop_triggered = False

        async def _wrapped_send_json(
            self: StarletteWebSocket, data: Any, mode: str = "text"
        ) -> None:
            nonlocal stop_triggered
            if (
                not stop_triggered
                and isinstance(data, dict)
                and data.get("type") == "frequency_update"
            ):
                stop_triggered = True
                subprocess.run(
                    [
                        sys.executable,
                        "-c",
                        (
                            "from fluctara.closedloop.coordinator import ClosedLoopCoordinator; "
                            "from fluctara.closedloop.state_mirror import ClosedLoopStateMirror; "
                            f"m = ClosedLoopStateMirror({str(mirror_db)!r}); "
                            "c = ClosedLoopCoordinator(); "
                            f"c.attach_state_mirror(m, {user_id!r}); "
                            "c.stop(); "
                            f"_, b = m.load_state({user_id!r}); "
                            "assert b is not None and not b.running"
                        ),
                    ],
                    check=True,
                    capture_output=True,
                    text=True,
                )
            await orig_send_json(self, data, mode=mode)

        monkeypatch.setattr(StarletteWebSocket, "send_json", _wrapped_send_json)

        client = TestClient(app)
        with client.websocket_connect(f"/ws/closedloop?token={token}") as ws:
            ws.send_json({"action": "start", "command_generation": True})
            started = ws.receive_json()
            assert started["type"] == "started"
            start_gen = started["command_generation"]

            # Active-generation ack is accepted while loop is running.
            ws.send_json(
                {
                    "action": "command_ack",
                    "command_generation": start_gen,
                    "target_hz": 10.0,
                }
            )
            ok_ack = ws.receive_json()
            assert ok_ack == {
                "type": "command_ack",
                "accepted": True,
                "command_generation": start_gen,
                "target_hz": 10.0,
            }

            eeg = [[0.01 * ((i % 17) - 8) for i in range(300)]]
            rr_stream = [
                760.0,
                1080.0,
                720.0,
                1100.0,
                690.0,
                1010.0,
                880.0,
                940.0,
                700.0,
                1120.0,
            ]
            revocation: dict[str, Any] | None = None
            delivered_freq: dict[str, Any] | None = None
            for rr in rr_stream:
                ws.send_json(
                    {
                        "action": "ingest",
                        "data": {"hr_rr_ms": rr, "eeg_channels": eeg},
                    }
                )
                first = ws.receive_json()
                if first["type"] == "adaptation" and str(
                    first["event"].get("action", "")
                ).startswith("adjust_frequency:"):
                    delivered_freq = ws.receive_json()
                    assert delivered_freq["type"] == "frequency_update"
                    assert delivered_freq["command_generation"] == start_gen
                    revocation = ws.receive_json()
                    break

            assert stop_triggered
            assert delivered_freq is not None
            assert revocation is not None
            assert revocation["type"] == "stopped"
            assert revocation["revoked_generation"] == start_gen
            assert revocation["command_generation"] > start_gen

            # Any client ack for the superseded generation is rejected.
            ws.send_json(
                {
                    "action": "command_ack",
                    "command_generation": start_gen,
                    "target_hz": float(delivered_freq["target_hz"]),
                }
            )
            stale_ack = ws.receive_json()
            assert stale_ack["type"] == "command_ack"
            assert stale_ack["accepted"] is False
            assert stale_ack["command_generation"] == revocation["command_generation"]
    finally:
        cl_provider.reset_coordinators()
        reset_rights_store()


_HOLD_GUARD_SCRIPT = """
import sys, time
from fluctara.closedloop.state_mirror import ClosedLoopStateMirror

mirror = ClosedLoopStateMirror(sys.argv[1])
with mirror.side_effect_guard(sys.argv[2]):
    print("held", flush=True)
    time.sleep(float(sys.argv[3]))
mirror.close()
"""


def test_ws_closedloop_mirror_flock_does_not_block_health_event_loop(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Cross-process account-guard flock waits must run off the event loop so /health stays fast."""
    import subprocess
    import time

    from fastapi.testclient import TestClient

    from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
    from fluctara.biometrics.demo_signals import simulated_rr_interval, synthetic_eeg_frame
    from fluctara.closedloop.provider import reset_coordinators
    from fluctara.platform.auth import ACCESS_COOKIE, create_token
    from fluctara.privacy.registry import notice_version_for
    from fluctara.server import _AUTH_SECRET, create_app

    account = "ws-loop-nonblock-user"
    mirror_db = tmp_path / "closedloop_mirror.db"
    monkeypatch.setenv("FLUCTARA_CLOSEDLOOP_STATE_DB_PATH", str(mirror_db))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_coordinators()
    reset_rights_store()
    get_rights_store().record_grant(
        account,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.nonblock",
    )
    token = create_token(account, _AUTH_SECRET)
    hold_seconds = 2.5

    try:
        with (
            TestClient(create_app()) as client,
            client.websocket_connect(
                "/ws/closedloop",
                headers={"Cookie": f"{ACCESS_COOKIE}={token}"},
            ) as ws,
        ):
            ws.send_json({"action": "start", "command_generation": True})
            started = ws.receive_json()
            assert started["type"] == "started"

            with subprocess.Popen(
                [
                    sys.executable,
                    "-c",
                    _HOLD_GUARD_SCRIPT,
                    str(mirror_db),
                    account,
                    str(hold_seconds),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            ) as holder:
                assert holder.stdout is not None
                assert holder.stdout.readline().strip() == "held"

                replies: list[str] = []

                def _drive_ingest() -> None:
                    """Send six ingest frames and record each reply's type."""
                    for step in range(1, 7):
                        ws.send_json(
                            {
                                "action": "ingest",
                                "data": {
                                    "hr_rr_ms": simulated_rr_interval(0.8, step),
                                    "eeg_channels": [synthetic_eeg_frame(step)],
                                },
                            }
                        )
                        frame = ws.receive_json()
                        replies.append(str(frame["type"]))
                        if frame["type"] == "adaptation" and str(
                            frame["event"].get("action", "")
                        ).startswith("adjust_frequency:"):
                            replies.append(str(ws.receive_json()["type"]))

                # The future re-raises an ingest failure in this thread and times out
                # when the ingest stalls, so no exception has to be captured by hand.
                executor = ThreadPoolExecutor(max_workers=1)
                try:
                    sender = executor.submit(_drive_ingest)
                    time.sleep(0.25)

                    health_latencies: list[float] = []
                    for _ in range(10):
                        t0 = time.perf_counter()
                        resp = client.get("/health")
                        health_latencies.append(time.perf_counter() - t0)
                        assert resp.status_code == 200
                        time.sleep(0.1)

                    sender.result(timeout=60)
                finally:
                    executor.shutdown(wait=False, cancel_futures=True)
                assert replies, "expected closedloop replies after guard release"
                assert max(health_latencies) < 0.75, (
                    f"/health stalled during flock hold: max={max(health_latencies):.3f}s"
                )
                holder.wait(timeout=30)
            assert holder.returncode == 0
    finally:
        reset_coordinators()
        reset_rights_store()


def test_closedloop_ws_command_ack_echoes_distinct_command_ids_and_validates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Overlapping command_ack messages echo their distinct command_id and validate input."""
    from fastapi.testclient import TestClient

    from fluctara.closedloop.provider import reset_coordinators
    from fluctara.platform.auth import ACCESS_COOKIE, create_token
    from fluctara.server import _AUTH_SECRET, create_app

    mirror_path = tmp_path / "closedloop_cmd_id.db"
    monkeypatch.setenv("FLUCTARA_CLOSEDLOOP_STATE_DB_PATH", str(mirror_path))
    monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "test-command-id-correlation-key-32b")
    reset_coordinators()
    token = create_token("ws-command-id-user", _AUTH_SECRET)
    try:
        app = create_app()
        with (
            TestClient(app) as client,
            client.websocket_connect(
                "/ws/closedloop",
                headers={"Cookie": f"{ACCESS_COOKIE}={token}"},
            ) as ws,
        ):
            ws.send_json({"action": "start", "demo": True, "command_generation": True})
            started = ws.receive_json()
            assert started["type"] == "started"
            gen = int(started["command_generation"])

            ws.send_json(
                {
                    "action": "command_ack",
                    "command_generation": gen,
                    "command_id": 1,
                    "target_hz": 8.0,
                }
            )
            ack1 = ws.receive_json()
            assert ack1 == {
                "type": "command_ack",
                "accepted": True,
                "command_generation": gen,
                "command_id": 1,
                "target_hz": 8.0,
            }

            ws.send_json(
                {
                    "action": "command_ack",
                    "command_generation": gen,
                    "command_id": 2,
                    "target_hz": 9.0,
                }
            )
            ack2 = ws.receive_json()
            assert ack2 == {
                "type": "command_ack",
                "accepted": True,
                "command_generation": gen,
                "command_id": 2,
                "target_hz": 9.0,
            }

            ws.send_json(
                {
                    "action": "command_ack",
                    "command_generation": gen,
                    "command_id": 0,
                    "target_hz": 9.0,
                }
            )
            err = ws.receive_json()
            assert err["type"] == "error"
            assert "command_id" in err["msg"]

            ws.send_json({"action": "stop"})
            stopped = ws.receive_json()
            assert stopped["type"] == "stopped"

            ws.send_json(
                {
                    "action": "command_ack",
                    "command_generation": gen,
                    "command_id": 3,
                    "target_hz": 10.0,
                }
            )
            rejected = ws.receive_json()
            assert rejected["type"] == "command_ack"
            assert rejected["accepted"] is False
            assert rejected["command_id"] == 3
    finally:
        reset_coordinators()


def test_reap_spawned_processes_terminates_live_worker_on_mid_test_failure() -> None:
    """Mid-test failure reaps live spawned workers instead of leaking them."""
    ctx = mp.get_context("spawn")
    started = ctx.Event()
    worker = ctx.Process(target=_worker_sleep_until_terminated, args=(started,))
    try:
        try:
            worker.start()
            assert started.wait(timeout=15.0)
            assert worker.is_alive() is True
            raise RuntimeError("simulated mid-test failure")
        except RuntimeError:
            pass
        finally:
            _reap_spawned_processes((worker,))

        assert worker.is_alive() is False
        assert worker.exitcode is not None
    finally:
        # Outer safety net ensures no live child survives even if the helper regresses.
        if worker.is_alive():
            worker.kill()
            worker.join(timeout=5.0)
