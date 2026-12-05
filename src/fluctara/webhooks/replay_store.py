# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Shared webhook replay store
"""Cross-worker record of webhook deliveries that have already been accepted.

The rows live in the same store the rate limiter uses
(``FLUCTARA_SHARED_COUNTERS_DB_PATH``, or Redis when that is the shared
backend). A key is kept until the caller-supplied expiry, which is the signed
timestamp plus the provider's tolerance, not the moment this process first
saw the request.
"""

from __future__ import annotations

import hmac
import math
import sqlite3
import threading
from pathlib import Path
from typing import Protocol

from fluctara.platform.sqlite_paths import ensure_sqlite_parent, init_sqlite_wal

REPLAY_ACQUIRED = "acquired"
REPLAY_IN_FLIGHT = "in_flight"
REPLAY_PROCESSED = "processed"

_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS webhook_replay (
        namespace TEXT NOT NULL,
        dedupe_key TEXT NOT NULL,
        expires_at REAL NOT NULL,
        state TEXT NOT NULL,
        PRIMARY KEY (namespace, dedupe_key)
    )""",
    """CREATE INDEX IF NOT EXISTS ix_webhook_replay_expires
        ON webhook_replay (expires_at)""",
)

_REDIS_FINISH = """
if redis.call("GET", KEYS[1]) == "inflight" then
  local ttl = redis.call("PTTL", KEYS[1])
  if ttl < 1 then ttl = 1 end
  redis.call("SET", KEYS[1], "processed", "PX", ttl)
end
return 1
"""

_REDIS_RELEASE = """
if redis.call("GET", KEYS[1]) == "inflight" then
  return redis.call("DEL", KEYS[1])
end
return 0
"""


def signatures_match(candidate: str, expected: str) -> bool:
    """Compare one presented signature with the expected hex digest.

    Both sides are bytes. A non-ASCII ``candidate`` is a mismatch, not a
    ``TypeError``. The comparison still runs when the lengths differ, using the
    expected bytes as the stand-in, so the digest length is not a shortcut.
    """
    presented = candidate.encode("utf-8")
    required = expected.encode("ascii")
    probe = presented if len(presented) == len(required) else required
    return hmac.compare_digest(probe, required) and len(presented) == len(required)


class ReplayStore(Protocol):
    """One shared replay table."""

    def claim(self, namespace: str, dedupe_key: str, expires_at: float, now: float) -> str:
        """Acquire the key, or report that it is in flight or already processed."""
        ...

    def finish(self, namespace: str, dedupe_key: str) -> None:
        """Mark an in-flight claim processed so a redelivery is an acknowledgement."""
        ...

    def release(self, namespace: str, dedupe_key: str) -> None:
        """Drop an in-flight claim so a retry can process the delivery."""
        ...

    def forget(self, namespace: str | None = None) -> None:
        """Drop remembered keys. ``None`` drops every namespace."""
        ...

    def close(self) -> None:
        """Release connections. The process-local memory store ignores this."""
        ...


class MemoryReplayStore:
    """Bounded in-process store used only when no shared backend is configured."""

    def __init__(self) -> None:
        """Start with no remembered deliveries."""
        self._lock = threading.Lock()
        self._rows: dict[tuple[str, str], tuple[float, str]] = {}

    def claim(self, namespace: str, dedupe_key: str, expires_at: float, now: float) -> str:
        """Record an in-flight claim, or report the live row."""
        if expires_at <= now:
            return REPLAY_PROCESSED
        key = (namespace, dedupe_key)
        with self._lock:
            self._prune(now)
            current = self._rows.get(key)
            if current is None:
                self._rows[key] = (expires_at, "inflight")
                return REPLAY_ACQUIRED
            _until, state = current
            if state == "processed":
                return REPLAY_PROCESSED
            return REPLAY_IN_FLIGHT

    def finish(self, namespace: str, dedupe_key: str) -> None:
        """Mark the in-flight row processed."""
        key = (namespace, dedupe_key)
        with self._lock:
            current = self._rows.get(key)
            if current is None or current[1] != "inflight":
                return
            self._rows[key] = (current[0], "processed")

    def release(self, namespace: str, dedupe_key: str) -> None:
        """Delete an in-flight row. A processed row stays."""
        key = (namespace, dedupe_key)
        with self._lock:
            current = self._rows.get(key)
            if current is not None and current[1] == "inflight":
                del self._rows[key]

    def forget(self, namespace: str | None = None) -> None:
        """Drop one namespace, or every namespace."""
        with self._lock:
            if namespace is None:
                self._rows.clear()
                return
            for key in [item for item in self._rows if item[0] == namespace]:
                del self._rows[key]

    def close(self) -> None:
        """Keep the process-local rows."""

    def _prune(self, now: float) -> None:
        expired = [key for key, (until, _state) in self._rows.items() if until <= now]
        for key in expired:
            del self._rows[key]


class SqliteReplayStore:
    """WAL SQLite replay rows in the rate limiter's shared database file."""

    def __init__(self, db_path: str | Path) -> None:
        """Open ``db_path`` and create the replay table if it is absent."""
        self._path = str(db_path)
        ensure_sqlite_parent(self._path)
        self._conn = sqlite3.connect(self._path, timeout=15.0, check_same_thread=False)
        init_sqlite_wal(self._conn, synchronous_normal=True, ddl=_SCHEMA)

    def claim(self, namespace: str, dedupe_key: str, expires_at: float, now: float) -> str:
        """Insert an in-flight row, or report the live row another worker holds."""
        if expires_at <= now:
            return REPLAY_PROCESSED
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            self._conn.execute("DELETE FROM webhook_replay WHERE expires_at <= ?", (now,))
            cursor = self._conn.execute(
                """
                INSERT OR IGNORE INTO webhook_replay
                    (namespace, dedupe_key, expires_at, state)
                VALUES (?, ?, ?, 'inflight')
                """,
                (namespace, dedupe_key, expires_at),
            )
            if cursor.rowcount == 1:
                self._conn.commit()
                return REPLAY_ACQUIRED
            row = self._conn.execute(
                """
                SELECT state FROM webhook_replay
                WHERE namespace = ? AND dedupe_key = ?
                """,
                (namespace, dedupe_key),
            ).fetchone()
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
        if row is not None and str(row[0]) == "processed":
            return REPLAY_PROCESSED
        return REPLAY_IN_FLIGHT

    def finish(self, namespace: str, dedupe_key: str) -> None:
        """Mark the in-flight row processed."""
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            self._conn.execute(
                """
                UPDATE webhook_replay SET state = 'processed'
                WHERE namespace = ? AND dedupe_key = ? AND state = 'inflight'
                """,
                (namespace, dedupe_key),
            )
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    def release(self, namespace: str, dedupe_key: str) -> None:
        """Delete an in-flight row so a retry can process it."""
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            self._conn.execute(
                """
                DELETE FROM webhook_replay
                WHERE namespace = ? AND dedupe_key = ? AND state = 'inflight'
                """,
                (namespace, dedupe_key),
            )
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    def forget(self, namespace: str | None = None) -> None:
        """Delete replay rows for one namespace, or all of them."""
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            if namespace is None:
                self._conn.execute("DELETE FROM webhook_replay")
            else:
                self._conn.execute(
                    "DELETE FROM webhook_replay WHERE namespace = ?",
                    (namespace,),
                )
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    def close(self) -> None:
        """Close the SQLite connection."""
        self._conn.close()


class RedisReplayStore:
    """Redis replay keys on the same server the rate limiter uses."""

    def __init__(self, redis_url: str) -> None:
        """Open a synchronous client for ``redis_url``."""
        import importlib

        redis_mod = importlib.import_module("redis")
        self._client = redis_mod.Redis.from_url(redis_url, decode_responses=True)
        self._prefix = "fluctara:webhook-replay"

    def _key(self, namespace: str, dedupe_key: str) -> str:
        return f"{self._prefix}:{namespace}:{dedupe_key}"

    def claim(self, namespace: str, dedupe_key: str, expires_at: float, now: float) -> str:
        """Set an in-flight key, or report the value another worker stored."""
        if expires_at <= now:
            return REPLAY_PROCESSED
        ttl = max(1, math.ceil(expires_at - now))
        name = self._key(namespace, dedupe_key)
        if self._client.set(name, "inflight", nx=True, ex=ttl):
            return REPLAY_ACQUIRED
        current = self._client.get(name)
        if current == "processed":
            return REPLAY_PROCESSED
        if current is None:
            return REPLAY_PROCESSED
        return REPLAY_IN_FLIGHT

    def finish(self, namespace: str, dedupe_key: str) -> None:
        """Replace an in-flight value with processed and keep its TTL."""
        self._client.eval(_REDIS_FINISH, 1, self._key(namespace, dedupe_key))

    def release(self, namespace: str, dedupe_key: str) -> None:
        """Delete an in-flight key. A processed key stays."""
        self._client.eval(_REDIS_RELEASE, 1, self._key(namespace, dedupe_key))

    def forget(self, namespace: str | None = None) -> None:
        """Delete matching keys. A full reset scans the prefix."""
        pattern = f"{self._prefix}:*" if namespace is None else f"{self._prefix}:{namespace}:*"
        keys = list(self._client.scan_iter(match=pattern, count=200))
        if keys:
            self._client.delete(*keys)

    def close(self) -> None:
        """Close the Redis client."""
        self._client.close()


_MEMORY = MemoryReplayStore()


def open_replay_store() -> ReplayStore:
    """Open the configured shared store, or the process-local memory store."""
    from fluctara.config import redis_url, shared_counters_db_path

    db_path = shared_counters_db_path()
    if db_path:
        return SqliteReplayStore(db_path)
    url = redis_url()
    if url:
        return RedisReplayStore(url)
    return _MEMORY


def release_replay_store(store: ReplayStore) -> None:
    """Close a connection opened for one claim. The memory store stays."""
    if isinstance(store, MemoryReplayStore):
        return
    store.close()


def claim_webhook_replay(
    namespace: str,
    dedupe_key: str,
    *,
    expires_at: float,
    now: float,
) -> str:
    """Acquire ``dedupe_key``, or report ``in_flight`` or ``processed``."""
    store = open_replay_store()
    try:
        return store.claim(namespace, dedupe_key, expires_at, now)
    finally:
        release_replay_store(store)


def _mutate_webhook_replay(namespace: str, dedupe_key: str, finish: bool) -> None:
    store = open_replay_store()
    try:
        if finish:
            store.finish(namespace, dedupe_key)
        else:
            store.release(namespace, dedupe_key)
    finally:
        release_replay_store(store)


def finish_webhook_delivery(namespace: str, dedupe_key: str) -> None:
    """Mark a claimed delivery processed."""
    _mutate_webhook_replay(namespace, dedupe_key, True)


def release_webhook_delivery(namespace: str, dedupe_key: str) -> None:
    """Drop an in-flight claim after processing failed."""
    _mutate_webhook_replay(namespace, dedupe_key, False)


def reset_webhook_replay_cache(namespace: str | None = None) -> None:
    """Drop remembered deliveries. Tests call this between cases."""
    store = open_replay_store()
    try:
        store.forget(namespace)
    finally:
        release_replay_store(store)
