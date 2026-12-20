# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Shared middleware counters
"""Cross-process rate-limit and daily-quota counters backed by SQLite or Redis.

In-memory rate-limit buckets and quota maps multiply every client's budget by
the number of API worker processes. Deployments with more than one worker pass a
:class:`SharedCounterStore` to :class:`~fluctara.middleware.rate_limiter.RateLimiterMiddleware`
and :class:`~fluctara.middleware.quota_manager.QuotaManagerMiddleware` so every
worker enforces one shared sliding window and one shared daily budget.
"""

from __future__ import annotations

import importlib
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from fluctara.platform.sqlite_paths import close_with_owner, ensure_sqlite_parent, init_sqlite_wal

_SCHEMA_DDL: tuple[str, ...] = (
    """CREATE TABLE IF NOT EXISTS rate_limit_hits (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        namespace TEXT NOT NULL,
        scope TEXT NOT NULL,
        bucket_key TEXT NOT NULL,
        ts REAL NOT NULL,
        expires_at REAL NOT NULL
    )""",
    """CREATE INDEX IF NOT EXISTS ix_rl_ns_scope_key_ts
        ON rate_limit_hits (namespace, scope, bucket_key, ts)""",
    """CREATE INDEX IF NOT EXISTS ix_rl_expires_at
        ON rate_limit_hits (expires_at)""",
    """CREATE TABLE IF NOT EXISTS quota_counters (
        subject_key TEXT NOT NULL,
        bucket TEXT NOT NULL,
        window_start REAL NOT NULL,
        count INTEGER NOT NULL,
        PRIMARY KEY (subject_key, bucket)
    )""",
)

# Atomic sliding-window check-and-record Lua script for Redis sorted sets.
# KEYS: [1] client zset key, [2] global zset key (unused when global_limit <= 0)
# ARGV: [1] now, [2] window_seconds, [3] client_limit, [4] global_limit (or 0),
#       [5] unique member id
_REDIS_RATE_LIMIT_LUA = """
local client_key = KEYS[1]
local global_key = KEYS[2]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local client_limit = tonumber(ARGV[3])
local global_limit = tonumber(ARGV[4])
local member = ARGV[5]
local cutoff = now - window
local ttl = math.ceil(window) + 5

redis.call("ZREMRANGEBYSCORE", client_key, "-inf", cutoff)
local client_count = redis.call("ZCARD", client_key)
if client_count >= client_limit then
    local oldest = redis.call("ZRANGE", client_key, 0, 0, "WITHSCORES")
    local oldest_ts = tonumber(oldest[2]) or now
    local retry = math.max(1, math.floor(window - (now - oldest_ts)) + 1)
    return {0, 0, -1, retry, "client"}
end

local global_count = 0
if global_limit > 0 then
    redis.call("ZREMRANGEBYSCORE", global_key, "-inf", cutoff)
    global_count = redis.call("ZCARD", global_key)
    if global_count >= global_limit then
        local goldest = redis.call("ZRANGE", global_key, 0, 0, "WITHSCORES")
        local goldest_ts = tonumber(goldest[2]) or now
        local retry = math.max(1, math.floor(window - (now - goldest_ts)) + 1)
        return {0, math.max(0, client_limit - client_count), 0, retry, "global"}
    end
end

redis.call("ZADD", client_key, now, member)
redis.call("EXPIRE", client_key, ttl)
local global_rem = -1
if global_limit > 0 then
    redis.call("ZADD", global_key, now, member)
    redis.call("EXPIRE", global_key, ttl)
    global_rem = math.max(0, global_limit - (global_count + 1))
end
return {1, math.max(0, client_limit - (client_count + 1)), global_rem, 0, ""}
"""

# Atomic per-subject daily quota increment with rolling window reset.
# KEYS: [1] quota key
# ARGV: [1] window_seconds
_REDIS_QUOTA_LUA = """
local key = KEYS[1]
local window = tonumber(ARGV[1])
local count = redis.call("INCR", key)
if count == 1 then
    redis.call("EXPIRE", key, math.ceil(window))
end
return count
"""


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    """Outcome of one atomic cross-process rate-limit check.

    Attributes
    ----------
    allowed : bool
        ``True`` when the request was admitted and recorded against its budgets.
    remaining : int
        Remaining per-client requests in the current sliding window.
    global_remaining : int | None
        Remaining aggregate requests across all clients, or ``None`` when no
        global budget is configured.
    retry_after : int
        Whole seconds until the oldest blocking hit expires (``0`` when allowed).
    limited_scope : str | None
        ``"client"`` or ``"global"`` when refused, otherwise ``None``.
    """

    allowed: bool
    remaining: int
    global_remaining: int | None
    retry_after: int
    limited_scope: str | None


class SharedCounterStore(Protocol):
    """Cross-process backend shared by rate-limit and quota middleware."""

    def check_rate_limit(
        self,
        *,
        namespace: str,
        client_key: str,
        limit: int,
        global_limit: int | None,
        window_seconds: int,
        now: float | None = None,
    ) -> RateLimitDecision:
        """Atomically prune expired hits, check budgets, and record one hit if allowed."""
        ...

    def increment_quota(
        self,
        *,
        subject_key: str,
        bucket: str,
        window_seconds: int,
        now: float | None = None,
    ) -> int:
        """Atomically increment a subject quota bucket and return the new count."""
        ...

    def close(self) -> None:
        """Release open connections held by this store."""
        ...


class _RedisEvalClient(Protocol):
    """Minimal synchronous Redis client contract used by :class:`RedisSharedCounterStore`."""

    def eval(self, script: str, numkeys: int, *keys_and_args: Any) -> Any:
        """Execute a Lua script atomically on the Redis server."""
        ...

    def close(self) -> None:
        """Close underlying network connections."""
        ...


class SqliteSharedCounterStore:
    """SQLite WAL + ``BEGIN IMMEDIATE`` shared counter store for multi-worker hosts.

    Uses wall-clock Unix timestamps (``time.time``) so sliding windows and daily
    quota resets compare consistently across independent worker processes.
    """

    def __init__(self, db_path: str | Path) -> None:
        """Initialise the SQLite shared sliding-window counter store at ``db_path``.

        Parameters
        ----------
        db_path : str | Path
            Filesystem path to the SQLite counter database, or ``":memory:"`` for
            an isolated in-process shared-cache test database.
        """
        self._db_path = str(db_path)
        self._in_memory = self._db_path == ":memory:"
        self._local = threading.local()
        self._conns_lock = threading.Lock()
        self._conns: list[sqlite3.Connection] = []
        self._sweep_lock = threading.Lock()
        self._last_rl_sweep = 0.0
        self._last_quota_sweep = 0.0
        if self._in_memory:
            self._memory_uri = f"file:fluctara-counters-{uuid.uuid4().hex}?mode=memory&cache=shared"
            keeper = sqlite3.connect(
                self._memory_uri, uri=True, timeout=15.0, check_same_thread=False
            )
            keeper.row_factory = sqlite3.Row
            for stmt in _SCHEMA_DDL:
                keeper.execute(stmt)
            keeper.commit()
            close_with_owner(self, keeper)
            self._conns.append(keeper)
        else:
            ensure_sqlite_parent(self._db_path)
            self._get_conn()

    def _get_conn(self) -> sqlite3.Connection:
        """Return the current thread's SQLite connection, initialising WAL on first use."""
        conn: sqlite3.Connection | None = getattr(self._local, "conn", None)
        if conn is None:
            conn = (
                sqlite3.connect(self._memory_uri, uri=True, timeout=15.0, check_same_thread=False)
                if self._in_memory
                else sqlite3.connect(self._db_path, timeout=15.0, check_same_thread=False)
            )
            conn.row_factory = sqlite3.Row
            if not self._in_memory:
                init_sqlite_wal(conn, synchronous_normal=True, ddl=_SCHEMA_DDL)
            self._local.conn = conn
            with self._conns_lock:
                close_with_owner(self, conn)
                self._conns.append(conn)
        return conn

    def check_rate_limit(
        self,
        *,
        namespace: str,
        client_key: str,
        limit: int,
        global_limit: int | None,
        window_seconds: int,
        now: float | None = None,
    ) -> RateLimitDecision:
        """Atomically check and record one request against per-client and global windows.

        Parameters
        ----------
        namespace : str
            Logical limiter family (for example ``"auth"`` or ``"audio"``).
        client_key : str
            Normalised client network key.
        limit : int
            Maximum requests allowed for ``client_key`` within ``window_seconds``.
        global_limit : int | None
            Optional aggregate maximum across every client in ``namespace``.
        window_seconds : int
            Sliding window length in seconds.
        now : float | None
            Optional explicit Unix timestamp for deterministic testing.

        Returns
        -------
        RateLimitDecision
            Admission decision and header counts.

        Raises
        ------
        Exception
            The rate limit store failed to complete its update.
        """
        ts = time.time() if now is None else now
        cutoff = ts - window_seconds
        conn = self._get_conn()
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute(
                "DELETE FROM rate_limit_hits "
                "WHERE namespace = ? AND scope = 'client' AND bucket_key = ? AND ts <= ?",
                (namespace, client_key, cutoff),
            )
            client_row = conn.execute(
                "SELECT COUNT(*), MIN(ts) FROM rate_limit_hits "
                "WHERE namespace = ? AND scope = 'client' AND bucket_key = ?",
                (namespace, client_key),
            ).fetchone()
            client_count = int(client_row[0])
            if client_count >= limit:
                oldest = float(client_row[1])
                retry_after = max(1, int(window_seconds - (ts - oldest)) + 1)
                conn.commit()
                return RateLimitDecision(
                    allowed=False,
                    remaining=0,
                    global_remaining=None,
                    retry_after=retry_after,
                    limited_scope="client",
                )

            global_count: int | None = None
            if global_limit is not None:
                conn.execute(
                    "DELETE FROM rate_limit_hits "
                    "WHERE namespace = ? AND scope = 'global' AND bucket_key = '*' AND ts <= ?",
                    (namespace, cutoff),
                )
                global_row = conn.execute(
                    "SELECT COUNT(*), MIN(ts) FROM rate_limit_hits "
                    "WHERE namespace = ? AND scope = 'global' AND bucket_key = '*'",
                    (namespace,),
                ).fetchone()
                global_count = int(global_row[0])
                if global_count >= global_limit:
                    goldest = float(global_row[1])
                    retry_after = max(1, int(window_seconds - (ts - goldest)) + 1)
                    conn.commit()
                    return RateLimitDecision(
                        allowed=False,
                        remaining=max(0, limit - client_count),
                        global_remaining=0,
                        retry_after=retry_after,
                        limited_scope="global",
                    )

            expires_at = ts + window_seconds
            conn.execute(
                "INSERT INTO rate_limit_hits "
                "(namespace, scope, bucket_key, ts, expires_at) "
                "VALUES (?, 'client', ?, ?, ?)",
                (namespace, client_key, ts, expires_at),
            )
            if global_limit is not None:
                conn.execute(
                    "INSERT INTO rate_limit_hits "
                    "(namespace, scope, bucket_key, ts, expires_at) "
                    "VALUES (?, 'global', '*', ?, ?)",
                    (namespace, ts, expires_at),
                )

            should_sweep = False
            with self._sweep_lock:
                if ts - self._last_rl_sweep >= window_seconds:
                    self._last_rl_sweep = ts
                    should_sweep = True
            if should_sweep:
                conn.execute("DELETE FROM rate_limit_hits WHERE expires_at <= ?", (ts,))

            conn.commit()
            global_remaining = (
                None
                if global_limit is None or global_count is None
                else max(0, global_limit - (global_count + 1))
            )
            return RateLimitDecision(
                allowed=True,
                remaining=max(0, limit - (client_count + 1)),
                global_remaining=global_remaining,
                retry_after=0,
                limited_scope=None,
            )
        except Exception:
            conn.rollback()
            raise

    def increment_quota(
        self,
        *,
        subject_key: str,
        bucket: str,
        window_seconds: int,
        now: float | None = None,
    ) -> int:
        """Atomically increment one subject's quota bucket, resetting past its window.

        Parameters
        ----------
        subject_key : str
            Authenticated user identifier or ``anonymous:<network>`` key.
        bucket : str
            Quota counter name (``"_total"`` or a resource name).
        window_seconds : int
            Duration of the rolling reset window in seconds.
        now : float | None
            Optional explicit Unix timestamp for deterministic testing.

        Returns
        -------
        int
            Updated counter value after this increment.

        Raises
        ------
        Exception
            The quota update could not be completed.
        """
        ts = time.time() if now is None else now
        conn = self._get_conn()
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                "SELECT window_start, count FROM quota_counters "
                "WHERE subject_key = ? AND bucket = ?",
                (subject_key, bucket),
            ).fetchone()
            if row is None or ts - float(row["window_start"]) > window_seconds:
                new_count = 1
                conn.execute(
                    "INSERT INTO quota_counters (subject_key, bucket, window_start, count) "
                    "VALUES (?, ?, ?, 1) "
                    "ON CONFLICT(subject_key, bucket) DO UPDATE SET "
                    "window_start = excluded.window_start, count = 1",
                    (subject_key, bucket, ts),
                )
            else:
                new_count = int(row["count"]) + 1
                conn.execute(
                    "UPDATE quota_counters SET count = ? WHERE subject_key = ? AND bucket = ?",
                    (new_count, subject_key, bucket),
                )

            should_sweep = False
            with self._sweep_lock:
                if ts - self._last_quota_sweep >= window_seconds:
                    self._last_quota_sweep = ts
                    should_sweep = True
            if should_sweep:
                conn.execute(
                    "DELETE FROM quota_counters WHERE window_start < ?",
                    (ts - window_seconds * 2,),
                )

            conn.commit()
            return new_count
        except Exception:
            conn.rollback()
            raise

    def close(self) -> None:
        """Close all SQLite connections created by this store."""
        with self._conns_lock:
            conns = list(self._conns)
            self._conns.clear()
        for conn in conns:
            conn.close()
        self._local = threading.local()


def _open_redis_sync_client(redis_url: str) -> _RedisEvalClient:
    """Construct a synchronous Redis client from ``redis_url``."""
    try:
        redis_mod: Any = importlib.import_module("redis")
    except ImportError as exc:
        raise RuntimeError("Redis shared counters require the optional 'redis' package") from exc
    client: _RedisEvalClient = redis_mod.Redis.from_url(redis_url, decode_responses=True)
    return client


class RedisSharedCounterStore:
    """Atomic Redis-backed shared counter store using Lua scripts."""

    def __init__(
        self,
        *,
        redis_url: str | None = None,
        client: _RedisEvalClient | None = None,
        key_prefix: str = "fluctara:counters",
    ) -> None:
        """Initialise the shared counter store backend.

        Parameters
        ----------
        redis_url : str | None
            Redis connection URL used when ``client`` is omitted.
        client : _RedisEvalClient | None
            Optional pre-built Redis client implementing ``eval`` and ``close``.
        key_prefix : str
            Prefix prepended to every Redis key managed by this store.

        Raises
        ------
        ValueError
            Neither a Redis URL nor a client was supplied.
        """
        if client is not None:
            self._client = client
        elif redis_url:
            self._client = _open_redis_sync_client(redis_url)
        else:
            raise ValueError("RedisSharedCounterStore requires either redis_url or client")
        self._prefix = key_prefix

    def check_rate_limit(
        self,
        *,
        namespace: str,
        client_key: str,
        limit: int,
        global_limit: int | None,
        window_seconds: int,
        now: float | None = None,
    ) -> RateLimitDecision:
        """Atomically evaluate per-client and optional global limits in Redis."""
        ts = time.time() if now is None else now
        client_zset = f"{self._prefix}:rl:{namespace}:client:{client_key}"
        global_zset = f"{self._prefix}:rl:{namespace}:global"
        member = f"{ts:.6f}:{uuid.uuid4().hex}"
        raw = self._client.eval(
            _REDIS_RATE_LIMIT_LUA,
            2,
            client_zset,
            global_zset,
            str(ts),
            str(window_seconds),
            str(limit),
            str(global_limit or 0),
            member,
        )
        allowed_flag, remaining, global_rem, retry_after, scope = raw
        scope_str = str(scope) if scope else None
        return RateLimitDecision(
            allowed=bool(int(allowed_flag)),
            remaining=int(remaining),
            global_remaining=None if int(global_rem) < 0 else int(global_rem),
            retry_after=int(retry_after),
            limited_scope=scope_str,
        )

    def increment_quota(
        self,
        *,
        subject_key: str,
        bucket: str,
        window_seconds: int,
        now: float | None = None,
    ) -> int:
        """Atomically increment a per-subject daily quota key in Redis."""
        del now
        key = f"{self._prefix}:quota:{subject_key}:{bucket}"
        result = self._client.eval(_REDIS_QUOTA_LUA, 1, key, str(window_seconds))
        return int(result)

    def close(self) -> None:
        """Close the underlying Redis client connection pool."""
        self._client.close()


def create_shared_counter_store(
    *,
    db_path: str | None = None,
    redis_url: str | None = None,
) -> SharedCounterStore | None:
    """Build the configured cross-process counter backend, or ``None`` for single-worker memory.

    When both ``db_path`` and ``redis_url`` are supplied, the explicit SQLite
    counter path takes precedence so operators can isolate counter I/O locally
    or target Redis across multiple hosts.

    Parameters
    ----------
    db_path : str | None
        Optional SQLite file path from ``FLUCTARA_SHARED_COUNTERS_DB_PATH``.
    redis_url : str | None
        Optional Redis URL from ``FLUCTARA_REDIS_URL``.

    Returns
    -------
    SharedCounterStore | None
        Configured shared backend, or ``None`` when neither setting is active.
    """
    if db_path:
        return SqliteSharedCounterStore(db_path)
    if redis_url:
        return RedisSharedCounterStore(redis_url=redis_url)
    return None
