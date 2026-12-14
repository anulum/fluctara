# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Shared safety-flight bundle store
"""Cross-worker copies of sealed safety-flight exports.

``RET-BIOMETRIC`` deletes this data on withdrawal, session end, or account
closure, without undue delay. The profile has no numeric period. Each export is
one copy of the 60-second flight window, so a copy older than that window is
dropped. An account keeps at most ``SAFETY_FLIGHT_BUNDLE_BOUND`` copies. The
rows live in the same shared store the rate limiter uses
(``FLUCTARA_SHARED_COUNTERS_DB_PATH``, or Redis when that is the shared
backend). Erasure deletes through that store, so every worker sees it.
"""

from __future__ import annotations

import sqlite3
import threading
import uuid
from pathlib import Path
from typing import Protocol

from fluctara.platform.sqlite_paths import close_with_owner, ensure_sqlite_parent, init_sqlite_wal

SAFETY_FLIGHT_RETENTION_PROFILE = "RET-BIOMETRIC"
# The worklet ring and the sealed export both cover this many seconds.
SAFETY_FLIGHT_WINDOW_S = 60.0
SAFETY_FLIGHT_BUNDLE_TTL_S = SAFETY_FLIGHT_WINDOW_S
# A running session posts the ring a handful of times. The oldest copy drops.
SAFETY_FLIGHT_BUNDLE_BOUND = 8

_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS safety_flight_bundles (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id TEXT NOT NULL,
        payload TEXT NOT NULL,
        stored_at REAL NOT NULL
    )""",
    """CREATE INDEX IF NOT EXISTS ix_safety_flight_user_stored
        ON safety_flight_bundles (user_id, stored_at)""",
)

_REDIS_APPEND = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local ttl = tonumber(ARGV[2])
local bound = tonumber(ARGV[3])
local payload = ARGV[4]
local member = ARGV[5]
redis.call("ZREMRANGEBYSCORE", key, "-inf", now - ttl)
redis.call("ZADD", key, now, member)
redis.call("SET", key .. ":p:" .. member, payload, "EX", math.ceil(ttl))
local count = redis.call("ZCARD", key)
local overflow = count - bound
if overflow > 0 then
  local dropped = redis.call("ZRANGE", key, 0, overflow - 1)
  for _, id in ipairs(dropped) do
    redis.call("DEL", key .. ":p:" .. id)
  end
  redis.call("ZREMRANGEBYRANK", key, 0, overflow - 1)
end
redis.call("EXPIRE", key, math.ceil(ttl))
return redis.call("ZCARD", key)
"""

_REDIS_COUNT = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local ttl = tonumber(ARGV[2])
local members = redis.call("ZRANGEBYSCORE", key, "-inf", now - ttl)
for _, id in ipairs(members) do
  redis.call("DEL", key .. ":p:" .. id)
end
redis.call("ZREMRANGEBYSCORE", key, "-inf", now - ttl)
return redis.call("ZCARD", key)
"""

_REDIS_FORGET = """
local key = KEYS[1]
local members = redis.call("ZRANGE", key, 0, -1)
for _, id in ipairs(members) do
  redis.call("DEL", key .. ":p:" .. id)
end
redis.call("DEL", key)
return #members
"""


class FlightBundleStore(Protocol):
    """One account's sealed flight exports, visible to every worker."""

    def append(self, user_id: str, payload: str, now: float) -> int:
        """Store one export and return how many this account still holds."""
        ...

    def count(self, user_id: str, now: float) -> int:
        """How many unexpired exports this account holds."""
        ...

    def forget(self, user_id: str) -> int:
        """Delete every export for this account and return how many went."""
        ...

    def close(self) -> None:
        """Release connections. A process-local memory store ignores this."""
        ...


class MemoryFlightBundleStore:
    """Bounded in-process store used only when no shared backend is configured."""

    def __init__(self) -> None:
        """Start an empty process-local bundle list."""
        self._lock = threading.Lock()
        self._rows: dict[str, list[tuple[float, str]]] = {}

    def append(self, user_id: str, payload: str, now: float) -> int:
        """Store one export, drop expired rows, and enforce the per-account bound."""
        with self._lock:
            self._prune(now)
            self._rows.setdefault(user_id, []).append((now, payload))
            self._trim(user_id, now)
            return len(self._rows.get(user_id, []))

    def count(self, user_id: str, now: float) -> int:
        """Return the unexpired exports for ``user_id``."""
        with self._lock:
            self._prune(now)
            return len(self._rows.get(user_id, []))

    def forget(self, user_id: str) -> int:
        """Delete every export for ``user_id``."""
        with self._lock:
            return len(self._rows.pop(user_id, []))

    def close(self) -> None:
        """Keep the process-local rows. Closing must not wipe a live account."""

    def _prune(self, now: float) -> None:
        cutoff = now - SAFETY_FLIGHT_BUNDLE_TTL_S
        for user_id in list(self._rows):
            kept = [row for row in self._rows[user_id] if row[0] > cutoff]
            if kept:
                self._rows[user_id] = kept
            else:
                del self._rows[user_id]

    def _trim(self, user_id: str, now: float) -> None:
        fresh = now - SAFETY_FLIGHT_BUNDLE_TTL_S
        rows = [row for row in self._rows.get(user_id, []) if row[0] > fresh]
        if len(rows) > SAFETY_FLIGHT_BUNDLE_BOUND:
            rows = rows[-SAFETY_FLIGHT_BUNDLE_BOUND:]
        if rows:
            self._rows[user_id] = rows
        else:
            self._rows.pop(user_id, None)


class SqliteFlightBundleStore:
    """WAL SQLite bundles in the rate limiter's shared database file."""

    def __init__(self, db_path: str | Path) -> None:
        """Open ``db_path`` and create the flight-bundle table if it is absent."""
        self._path = str(db_path)
        ensure_sqlite_parent(self._path)
        self._conn = sqlite3.connect(self._path, timeout=15.0, check_same_thread=False)
        close_with_owner(self, self._conn)
        init_sqlite_wal(self._conn, synchronous_normal=True, ddl=_SCHEMA)

    def append(self, user_id: str, payload: str, now: float) -> int:
        """Insert one export and keep only the newest bounded unexpired rows."""
        cutoff = now - SAFETY_FLIGHT_BUNDLE_TTL_S
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            self._conn.execute(
                "DELETE FROM safety_flight_bundles WHERE stored_at <= ?",
                (cutoff,),
            )
            self._conn.execute(
                "INSERT INTO safety_flight_bundles (user_id, payload, stored_at) VALUES (?, ?, ?)",
                (user_id, payload, now),
            )
            self._conn.execute(
                """
                DELETE FROM safety_flight_bundles
                WHERE user_id = ?
                  AND id NOT IN (
                    SELECT id FROM safety_flight_bundles
                    WHERE user_id = ? AND stored_at > ?
                    ORDER BY stored_at DESC, id DESC
                    LIMIT ?
                  )
                """,
                (user_id, user_id, cutoff, SAFETY_FLIGHT_BUNDLE_BOUND),
            )
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
        return self.count(user_id, now)

    def count(self, user_id: str, now: float) -> int:
        """Return unexpired exports for ``user_id``."""
        cutoff = now - SAFETY_FLIGHT_BUNDLE_TTL_S
        row = self._conn.execute(
            """
            SELECT COUNT(*) FROM safety_flight_bundles
            WHERE user_id = ? AND stored_at > ?
            """,
            (user_id, cutoff),
        ).fetchone()
        return int(row[0] if row else 0)

    def forget(self, user_id: str) -> int:
        """Delete every export for ``user_id``, including ones already past the window."""
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            deleted = self._conn.execute(
                "DELETE FROM safety_flight_bundles WHERE user_id = ?",
                (user_id,),
            ).rowcount
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
        return int(deleted)

    def close(self) -> None:
        """Close the SQLite connection."""
        self._conn.close()


class RedisFlightBundleStore:
    """Redis flight bundles on the same server the rate limiter uses."""

    def __init__(self, redis_url: str) -> None:
        """Open a synchronous client for ``redis_url``."""
        import importlib

        redis_mod = importlib.import_module("redis")
        self._client = redis_mod.Redis.from_url(redis_url, decode_responses=True)
        self._prefix = "fluctara:safety-flight"

    def _key(self, user_id: str) -> str:
        return f"{self._prefix}:{user_id}"

    def append(self, user_id: str, payload: str, now: float) -> int:
        """Atomically append one export, expire the window, and enforce the bound."""
        raw = self._client.eval(
            _REDIS_APPEND,
            1,
            self._key(user_id),
            str(now),
            str(SAFETY_FLIGHT_BUNDLE_TTL_S),
            str(SAFETY_FLIGHT_BUNDLE_BOUND),
            payload,
            uuid.uuid4().hex,
        )
        return int(raw)

    def count(self, user_id: str, now: float) -> int:
        """Return unexpired exports for ``user_id``."""
        raw = self._client.eval(
            _REDIS_COUNT,
            1,
            self._key(user_id),
            str(now),
            str(SAFETY_FLIGHT_BUNDLE_TTL_S),
        )
        return int(raw)

    def forget(self, user_id: str) -> int:
        """Delete every export for ``user_id`` on this Redis server."""
        raw = self._client.eval(_REDIS_FORGET, 1, self._key(user_id))
        return int(raw)

    def close(self) -> None:
        """Close the Redis client."""
        self._client.close()


_MEMORY = MemoryFlightBundleStore()


def open_flight_bundle_store() -> FlightBundleStore:
    """Open the configured shared store, or the process-local memory store.

    A SQLite or Redis store is a new connection. The memory store is one object
    for the process, because a single worker has no other process to share with.
    """
    from fluctara.config import redis_url, shared_counters_db_path

    db_path = shared_counters_db_path()
    if db_path:
        return SqliteFlightBundleStore(db_path)
    url = redis_url()
    if url:
        return RedisFlightBundleStore(url)
    return _MEMORY


def release_flight_bundle_store(store: FlightBundleStore) -> None:
    """Close a connection opened for one request. The memory store stays."""
    if isinstance(store, MemoryFlightBundleStore):
        return
    store.close()
