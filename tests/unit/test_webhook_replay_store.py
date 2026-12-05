# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Shared webhook replay store tests
"""Two connections to the rate-limiter database see one webhook claim."""

from __future__ import annotations

import importlib
import sqlite3
from pathlib import Path
from typing import Any, cast

import pytest

from fluctara.webhooks.replay_store import (
    MemoryReplayStore,
    RedisReplayStore,
    SqliteReplayStore,
    _mutate_webhook_replay,
    claim_webhook_replay,
    finish_webhook_delivery,
    open_replay_store,
    release_replay_store,
    release_webhook_delivery,
    reset_webhook_replay_cache,
    signatures_match,
)


def test_two_connections_share_one_claim(tmp_path: Path) -> None:
    path = tmp_path / "counters.sqlite"
    first = SqliteReplayStore(path)
    second = SqliteReplayStore(path)
    try:
        assert first.claim("terra", "t.digest", expires_at=500.0, now=100.0).state == "acquired"
        assert second.claim("terra", "t.digest", expires_at=500.0, now=200.0).state == "in_flight"
        first.finish("terra", "t.digest", expires_at=5_000.0, now=200.0)
        assert second.claim("terra", "t.digest", expires_at=500.0, now=200.0).state == "processed"
        polar = second.claim("polar", "msg-1", expires_at=500.0, now=200.0)
        assert polar.state == "acquired"
        second.release("polar", "msg-1", polar.token)
        assert first.claim("polar", "msg-1", expires_at=500.0, now=200.0).state == "acquired"
        first.forget("terra")
        assert second.claim("terra", "t.digest", expires_at=500.0, now=200.0).state == "acquired"
    finally:
        first.close()
        second.close()


def test_an_expired_in_flight_lease_can_be_claimed_again(tmp_path: Path) -> None:
    """A hard-killed worker's claim ends with the lease, not the signature window."""
    path = tmp_path / "counters.sqlite"
    first = SqliteReplayStore(path)
    second = SqliteReplayStore(path)
    try:
        now = 1_000.0
        assert first.claim("polar", "msg-lease", expires_at=now + 30, now=now).state == "acquired"
        assert (
            second.claim("polar", "msg-lease", expires_at=now + 40, now=now + 10).state
            == "in_flight"
        )
        assert (
            second.claim("polar", "msg-lease", expires_at=now + 70, now=now + 31).state
            == "acquired"
        )
    finally:
        first.close()
        second.close()


def test_a_processed_marker_outlives_the_five_minute_signature_window(tmp_path: Path) -> None:
    """A fresh signature of a finished id stays processed until the retention horizon."""
    path = tmp_path / "counters.sqlite"
    store = SqliteReplayStore(path)
    try:
        now = 5_000.0
        assert store.claim("polar", "msg-kept", expires_at=now + 30, now=now).state == "acquired"
        store.finish("polar", "msg-kept", expires_at=now + 10_800, now=now)
        assert (
            store.claim("polar", "msg-kept", expires_at=now + 430, now=now + 400).state
            == "processed"
        )
        assert (
            store.claim("polar", "msg-kept", expires_at=now + 10_900, now=now + 10_801).state
            == "acquired"
        )
    finally:
        store.close()


def test_a_non_ascii_signature_does_not_match() -> None:
    assert signatures_match("é" * 64, "ab" * 32) is False
    assert signatures_match("ab" * 32, "ab" * 32) is True


def test_memory_store_drops_expired_rows_and_keeps_processed_ones() -> None:
    """A memory store expires a claim, keeps a finished row, and forgets every namespace."""
    store = MemoryReplayStore()
    assert store.claim("polar", "old", expires_at=10.0, now=10.0).state == "processed"
    assert store.claim("polar", "short", expires_at=15.0, now=10.0).state == "acquired"
    live = store.claim("polar", "live", expires_at=40.0, now=20.0)
    assert live.state == "acquired"
    assert store.claim("polar", "live", expires_at=40.0, now=20.0).state == "in_flight"
    store.release("polar", "live", live.token)
    assert store.claim("polar", "live", expires_at=40.0, now=20.0).state == "acquired"
    store.finish("polar", "missing", expires_at=80.0, now=20.0)
    kept = store.claim("polar", "live", expires_at=40.0, now=20.0)
    store.finish("polar", "live", expires_at=80.0, now=20.0)
    store.finish("polar", "live", expires_at=90.0, now=20.0)
    store.release("polar", "live", kept.token)
    store.release("polar", "absent", "not-the-owner")
    assert store.claim("polar", "live", expires_at=90.0, now=20.0).state == "processed"
    assert store.claim("terra", "other", expires_at=40.0, now=20.0).state == "acquired"
    store.forget("terra")
    store.forget()
    assert store.claim("polar", "live", expires_at=40.0, now=20.0).state == "acquired"
    store.close()


def test_sqlite_refuses_an_expired_claim_and_can_forget_every_namespace(tmp_path: Path) -> None:
    """A claim whose window has already closed is processed, and a full forget drops every row."""
    store = SqliteReplayStore(tmp_path / "counters.sqlite")
    try:
        assert store.claim("polar", "late", expires_at=10.0, now=10.0).state == "processed"
        assert store.claim("polar", "kept", expires_at=40.0, now=10.0).state == "acquired"
        assert store.claim("terra", "kept", expires_at=40.0, now=10.0).state == "acquired"
        store.forget()
        assert store.claim("polar", "kept", expires_at=40.0, now=10.0).state == "acquired"
    finally:
        store.close()


class _FailingConnection:
    """Forwards SQLite calls and raises when a statement contains one fragment."""

    def __init__(self, connection: sqlite3.Connection, fragment: str) -> None:
        self._connection = connection
        self._fragment = fragment

    def execute(self, sql: str, parameters: Any = ()) -> sqlite3.Cursor:
        if self._fragment in sql:
            raise sqlite3.OperationalError(self._fragment)
        return self._connection.execute(sql, parameters)

    def commit(self) -> None:
        self._connection.commit()

    def rollback(self) -> None:
        self._connection.rollback()

    def close(self) -> None:
        self._connection.close()


def test_sqlite_errors_roll_the_claim_back(tmp_path: Path) -> None:
    """A failed write rolls back, and the same key can be claimed afterwards."""
    store = SqliteReplayStore(tmp_path / "counters.sqlite")
    real = store._conn

    def fail(fragment: str) -> None:
        store._conn = cast(sqlite3.Connection, _FailingConnection(real, fragment))

    try:
        fail("INSERT")
        with pytest.raises(sqlite3.OperationalError, match="INSERT"):
            store.claim("polar", "row", expires_at=40.0, now=10.0)
        fail("UPDATE")
        with pytest.raises(sqlite3.OperationalError, match="UPDATE"):
            store.finish("polar", "row", expires_at=80.0, now=10.0)
        fail("state = 'inflight'")
        with pytest.raises(sqlite3.OperationalError, match="inflight"):
            store.release("polar", "row", "token")
        fail("DELETE FROM webhook_replay")
        with pytest.raises(sqlite3.OperationalError, match="DELETE"):
            store.forget()
        store._conn = real
        assert store.claim("polar", "row", expires_at=40.0, now=10.0).state == "acquired"
    finally:
        store.close()


class _FakeRedis:
    """In-memory Redis double whose keys expire on the simulated clock."""

    def __init__(self) -> None:
        self.store: dict[str, tuple[str, float]] = {}
        self.now_ms = 0.0
        self.closed = False

    def _live(self, name: str) -> str | None:
        item = self.store.get(name)
        if item is None:
            return None
        value, expires_at = item
        if expires_at <= self.now_ms:
            del self.store[name]
            return None
        return value

    def eval(self, script: str, _numkeys: int, key: str, *args: object) -> str | int:
        """Run the replay scripts against keys that honour ``PX`` expiry."""
        if "inflight:" in script and "ARGV[2]" in script:
            current = self._live(key)
            if current == "processed":
                return "processed"
            if isinstance(current, str) and current.startswith("inflight:"):
                return "in_flight"
            ttl_ms = float(cast(int, args[0]))
            self.store[key] = (f"inflight:{args[1]}", self.now_ms + ttl_ms)
            return "acquired"
        if "PTTL" in script:
            current = self._live(key)
            ttl_ms = float(cast(int, args[0]))
            if current == "processed":
                _value, expires_at = self.store[key]
                remaining = expires_at - self.now_ms
                if remaining > ttl_ms:
                    return 1
            self.store[key] = ("processed", self.now_ms + ttl_ms)
            return 1
        token = str(args[0]) if args else ""
        if self._live(key) == f"inflight:{token}":
            del self.store[key]
            return 1
        return 0

    def scan_iter(self, *, match: str, count: int = 200) -> Any:
        prefix = match.rstrip("*")
        for key in list(self.store):
            self._live(key)
            if key in self.store and key.startswith(prefix):
                yield key

    def delete(self, *keys: str) -> int:
        removed = 0
        for key in keys:
            removed += 1 if self.store.pop(key, None) is not None else 0
        return removed

    def close(self) -> None:
        self.closed = True


class _RedisModule:
    def __init__(self, client: _FakeRedis) -> None:
        self.Redis = type(
            "Redis",
            (),
            {"from_url": staticmethod(lambda *_args, **_kwargs: client)},
        )


def test_redis_store_follows_the_same_claim_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    """A Redis URL is the shared store when no SQLite path is configured."""
    fake = _FakeRedis()
    real_import = importlib.import_module

    def import_module(name: str, package: str | None = None) -> Any:
        if name == "redis":
            return _RedisModule(fake)
        return real_import(name, package)

    monkeypatch.setattr(importlib, "import_module", import_module)
    monkeypatch.setattr("fluctara.config.shared_counters_db_path", lambda: "")
    monkeypatch.setattr("fluctara.config.redis_url", lambda: "redis://replay/0")
    store = open_replay_store()
    assert isinstance(store, RedisReplayStore)
    try:
        assert store.claim("polar", "late", expires_at=10.0, now=10.0).state == "processed"
        owned = store.claim("polar", "id", expires_at=50.0, now=10.0)
        assert owned.state == "acquired"
        assert store.claim("polar", "id", expires_at=50.0, now=10.0).state == "in_flight"
        store.finish("polar", "id", expires_at=80.0, now=10.0)
        store.release("polar", "id", owned.token)
        assert store.claim("polar", "id", expires_at=90.0, now=10.0).state == "processed"
        fake.now_ms = 1_000_000.0
        assert store.claim("polar", "missing", expires_at=1_050.0, now=1_000.0).state == "acquired"
        assert store.claim("terra", "other", expires_at=50.0, now=10.0).state == "acquired"
        store.forget("absent")
        store.forget("terra")
        assert store.claim("terra", "other", expires_at=50.0, now=10.0).state == "acquired"
        store.forget()
        assert store.claim("polar", "id", expires_at=50.0, now=10.0).state == "acquired"
    finally:
        release_replay_store(store)
    assert fake.closed


def test_helpers_open_the_configured_sqlite_store(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The module helpers claim, finish, release, and forget through the shared SQLite file."""
    monkeypatch.setattr(
        "fluctara.config.shared_counters_db_path", lambda: str(tmp_path / "counters.sqlite")
    )
    monkeypatch.setattr("fluctara.config.redis_url", lambda: "")
    first = claim_webhook_replay("polar", "id", expires_at=40.0, now=10.0)
    assert first.state == "acquired"
    assert claim_webhook_replay("polar", "id", expires_at=40.0, now=10.0).state == "in_flight"
    release_webhook_delivery("polar", "id", first.token)
    assert claim_webhook_replay("polar", "id", expires_at=40.0, now=10.0).state == "acquired"
    finish_webhook_delivery("polar", "id", expires_at=80.0, now=10.0)
    assert claim_webhook_replay("polar", "id", expires_at=90.0, now=10.0).state == "processed"
    reset_webhook_replay_cache("polar")
    assert claim_webhook_replay("polar", "id", expires_at=40.0, now=10.0).state == "acquired"
    reset_webhook_replay_cache()
    assert claim_webhook_replay("polar", "id", expires_at=40.0, now=10.0).state == "acquired"


def test_finish_after_the_lease_and_a_stale_release_are_fenced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One slow finish blocks the retry, and a stale token cannot evict the new owner.

    Memory, SQLite, and Redis each see a finish at 31 seconds and a claim at
    35 seconds. The first worker's release then leaves the second worker's lease
    in place.
    """
    import importlib

    fake = _FakeRedis()
    real_import = importlib.import_module

    def import_module(name: str, package: str | None = None) -> Any:
        if name == "redis":
            return _RedisModule(fake)
        return real_import(name, package)

    monkeypatch.setattr(importlib, "import_module", import_module)
    redis_store = RedisReplayStore("redis://replay/0")
    stores = (
        MemoryReplayStore(),
        SqliteReplayStore(tmp_path / "fenced.sqlite"),
        redis_store,
    )
    try:
        for store in stores:
            if store is redis_store:
                fake.now_ms = 0.0
            first = store.claim("polar", "slow", expires_at=30.0, now=0.0)
            assert first.state == "acquired"
            if store is redis_store:
                fake.now_ms = 31_000.0
            store.finish("polar", "slow", expires_at=31.0 + 10_800.0, now=31.0)
            if store is redis_store:
                fake.now_ms = 35_000.0
            assert store.claim("polar", "slow", expires_at=65.0, now=35.0).state == "processed"
            store.finish("polar", "slow", expires_at=45.0, now=35.0)
            if store is redis_store:
                fake.now_ms = 100_000.0
            owner = store.claim("polar", "takeover", expires_at=130.0, now=100.0)
            assert owner.state == "acquired"
            if store is redis_store:
                fake.now_ms = 131_000.0
            successor = store.claim("polar", "takeover", expires_at=161.0, now=131.0)
            assert successor.state == "acquired"
            store.release("polar", "takeover", owner.token)
            assert (
                store.claim("polar", "takeover", expires_at=161.0, now=133.0).state == "in_flight"
            )
            store.release("polar", "takeover", successor.token)
            assert store.claim("polar", "takeover", expires_at=163.0, now=133.0).state == "acquired"
            store.finish("polar", "takeover", expires_at=133.0, now=133.0)
    finally:
        stores[1].close()
        redis_store.close()


def test_a_processed_marker_requires_an_expiry(monkeypatch: pytest.MonkeyPatch) -> None:
    """Finishing a claim without an expiry is refused."""
    monkeypatch.setattr("fluctara.config.shared_counters_db_path", lambda: "")
    monkeypatch.setattr("fluctara.config.redis_url", lambda: "")
    with pytest.raises(ValueError, match="processed marker"):
        _mutate_webhook_replay("polar", "id", finish=True)
