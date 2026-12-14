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
backend). An in-flight claim lasts only its lease and carries a fencing
token. ``finish`` records the processed marker even after that lease has
expired. ``release`` deletes a claim only when the token matches.
"""

from __future__ import annotations

import hmac
import math
import secrets
import sqlite3
import threading
from pathlib import Path
from typing import NamedTuple, Protocol

from fluctara.platform.sqlite_paths import close_with_owner, ensure_sqlite_parent, init_sqlite_wal

REPLAY_ACQUIRED = "acquired"
REPLAY_IN_FLIGHT = "in_flight"
REPLAY_PROCESSED = "processed"

# Polar retries a failed delivery at most 10 times, with at most 20 minutes
# between attempts (https://polar.sh/docs/integrate/webhooks/delivery). Nine
# gaps at that maximum is the longest automatic retry span. The five-minute
# signature tolerance is a separate check and is not this retention.
POLAR_PROCESSED_RETENTION_S = 9 * 20 * 60

# Terra refuses a signed timestamp only when it is more than five minutes away
# (``abs(now - t) > TERRA_SIGNATURE_TOLERANCE_S``). The instant ``t + 300`` is
# still accepted. Every store drops a row when ``expires_at <= now``, so the
# processed marker has to outlast that inclusive instant by one second.
TERRA_PROCESSED_RETENTION_S = 301

# Polar waits 10 seconds and Terra waits 8 seconds for the HTTP response.
# A hard-killed worker never releases its claim. After this lease a new
# attempt may process; until then a duplicate is told to retry.
WEBHOOK_IN_FLIGHT_LEASE_S = 30

_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS webhook_replay (
        namespace TEXT NOT NULL,
        dedupe_key TEXT NOT NULL,
        expires_at REAL NOT NULL,
        state TEXT NOT NULL,
        owner_token TEXT NOT NULL DEFAULT '',
        PRIMARY KEY (namespace, dedupe_key)
    )""",
    """CREATE INDEX IF NOT EXISTS ix_webhook_replay_expires
        ON webhook_replay (expires_at)""",
)

_REDIS_CLAIM = """
local current = redis.call("GET", KEYS[1])
if current == "processed" then
  return "processed"
end
if type(current) == "string" and string.sub(current, 1, 9) == "inflight:" then
  return "in_flight"
end
redis.call("SET", KEYS[1], "inflight:" .. ARGV[2], "PX", ARGV[1])
return "acquired"
"""

_REDIS_FINISH = """
local current = redis.call("GET", KEYS[1])
local ttl = tonumber(ARGV[1])
if current == "processed" then
  local pttl = redis.call("PTTL", KEYS[1])
  if pttl > ttl then
    return 1
  end
end
redis.call("SET", KEYS[1], "processed", "PX", ttl)
return 1
"""

_REDIS_RELEASE = """
if redis.call("GET", KEYS[1]) == "inflight:" .. ARGV[1] then
  return redis.call("DEL", KEYS[1])
end
return 0
"""


class ReplayClaim(NamedTuple):
    """One claim outcome and the fencing token when this caller owns the lease."""

    state: str
    token: str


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

    def claim(self, namespace: str, dedupe_key: str, expires_at: float, now: float) -> ReplayClaim:
        """Acquire the key, or report that it is in flight or already processed.

        An acquired claim carries the fencing token ``release`` must present.
        """
        ...

    def finish(self, namespace: str, dedupe_key: str, expires_at: float, now: float) -> None:
        """Record the processed marker until ``expires_at``, even if the lease expired."""
        ...

    def release(self, namespace: str, dedupe_key: str, token: str) -> None:
        """Drop the in-flight claim when ``token`` is the current lease owner."""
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
        self._rows: dict[tuple[str, str], tuple[float, str, str]] = {}

    def claim(self, namespace: str, dedupe_key: str, expires_at: float, now: float) -> ReplayClaim:
        """Record an in-flight claim, or report the live row."""
        if expires_at <= now:
            return ReplayClaim(REPLAY_PROCESSED, "")
        key = (namespace, dedupe_key)
        with self._lock:
            self._prune(now)
            current = self._rows.get(key)
            if current is None:
                token = secrets.token_hex(16)
                self._rows[key] = (expires_at, "inflight", token)
                return ReplayClaim(REPLAY_ACQUIRED, token)
            _until, state, _token = current
            if state == "processed":
                return ReplayClaim(REPLAY_PROCESSED, "")
            return ReplayClaim(REPLAY_IN_FLIGHT, "")

    def finish(self, namespace: str, dedupe_key: str, expires_at: float, now: float) -> None:
        """Record the processed marker even when the in-flight lease has expired."""
        if expires_at <= now:
            return
        key = (namespace, dedupe_key)
        with self._lock:
            self._prune(now)
            current = self._rows.get(key)
            if current is not None and current[1] == "processed":
                self._rows[key] = (max(current[0], expires_at), "processed", "")
                return
            self._rows[key] = (expires_at, "processed", "")

    def release(self, namespace: str, dedupe_key: str, token: str) -> None:
        """Delete the in-flight row only when ``token`` owns it."""
        key = (namespace, dedupe_key)
        with self._lock:
            current = self._rows.get(key)
            if (
                current is not None
                and current[1] == "inflight"
                and hmac.compare_digest(current[2], token)
            ):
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
        expired = [key for key, (until, _state, _token) in self._rows.items() if until <= now]
        for key in expired:
            del self._rows[key]


class SqliteReplayStore:
    """WAL SQLite replay rows in the rate limiter's shared database file."""

    def __init__(self, db_path: str | Path) -> None:
        """Open ``db_path`` and create the replay table if it is absent."""
        self._path = str(db_path)
        ensure_sqlite_parent(self._path)
        self._conn = sqlite3.connect(self._path, timeout=15.0, check_same_thread=False)
        close_with_owner(self, self._conn)
        init_sqlite_wal(self._conn, synchronous_normal=True, ddl=_SCHEMA)

    def claim(self, namespace: str, dedupe_key: str, expires_at: float, now: float) -> ReplayClaim:
        """Insert an in-flight row, or report the live row another worker holds."""
        if expires_at <= now:
            return ReplayClaim(REPLAY_PROCESSED, "")
        token = secrets.token_hex(16)
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            self._conn.execute("DELETE FROM webhook_replay WHERE expires_at <= ?", (now,))
            cursor = self._conn.execute(
                """
                INSERT OR IGNORE INTO webhook_replay
                    (namespace, dedupe_key, expires_at, state, owner_token)
                VALUES (?, ?, ?, 'inflight', ?)
                """,
                (namespace, dedupe_key, expires_at, token),
            )
            if cursor.rowcount == 1:
                self._conn.commit()
                return ReplayClaim(REPLAY_ACQUIRED, token)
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
            return ReplayClaim(REPLAY_PROCESSED, "")
        return ReplayClaim(REPLAY_IN_FLIGHT, "")

    def finish(self, namespace: str, dedupe_key: str, expires_at: float, now: float) -> None:
        """Record the processed marker even when the in-flight lease has expired."""
        if expires_at <= now:
            return
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            self._conn.execute("DELETE FROM webhook_replay WHERE expires_at <= ?", (now,))
            self._conn.execute(
                """
                INSERT INTO webhook_replay
                    (namespace, dedupe_key, expires_at, state, owner_token)
                VALUES (?, ?, ?, 'processed', '')
                ON CONFLICT(namespace, dedupe_key) DO UPDATE SET
                    state = 'processed',
                    owner_token = '',
                    expires_at = CASE
                        WHEN webhook_replay.state = 'processed'
                        THEN MAX(webhook_replay.expires_at, excluded.expires_at)
                        ELSE excluded.expires_at
                    END
                """,
                (namespace, dedupe_key, expires_at),
            )
            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise

    def release(self, namespace: str, dedupe_key: str, token: str) -> None:
        """Delete the in-flight row only when ``token`` owns it."""
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            self._conn.execute(
                """
                DELETE FROM webhook_replay
                WHERE namespace = ? AND dedupe_key = ? AND state = 'inflight'
                    AND owner_token = ?
                """,
                (namespace, dedupe_key, token),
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

    def claim(self, namespace: str, dedupe_key: str, expires_at: float, now: float) -> ReplayClaim:
        """Set an in-flight key, or report the value another worker stored."""
        if expires_at <= now:
            return ReplayClaim(REPLAY_PROCESSED, "")
        ttl_ms = max(1, math.ceil((expires_at - now) * 1000))
        token = secrets.token_hex(16)
        current = self._client.eval(
            _REDIS_CLAIM, 1, self._key(namespace, dedupe_key), ttl_ms, token
        )
        if current == REPLAY_ACQUIRED:
            return ReplayClaim(REPLAY_ACQUIRED, token)
        if current == REPLAY_PROCESSED:
            return ReplayClaim(REPLAY_PROCESSED, "")
        return ReplayClaim(REPLAY_IN_FLIGHT, "")

    def finish(self, namespace: str, dedupe_key: str, expires_at: float, now: float) -> None:
        """Record the processed marker even when the in-flight lease has expired."""
        if expires_at <= now:
            return
        ttl_ms = max(1, math.ceil((expires_at - now) * 1000))
        self._client.eval(_REDIS_FINISH, 1, self._key(namespace, dedupe_key), ttl_ms)

    def release(self, namespace: str, dedupe_key: str, token: str) -> None:
        """Delete the in-flight key only when ``token`` owns it."""
        self._client.eval(_REDIS_RELEASE, 1, self._key(namespace, dedupe_key), token)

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
) -> ReplayClaim:
    """Acquire ``dedupe_key``, or report ``in_flight`` or ``processed``.

    The token is set only when this caller acquired the lease.
    """
    store = open_replay_store()
    try:
        return store.claim(namespace, dedupe_key, expires_at, now)
    finally:
        release_replay_store(store)


def _mutate_webhook_replay(
    namespace: str,
    dedupe_key: str,
    *,
    finish: bool,
    expires_at: float | None = None,
    now: float | None = None,
    token: str = "",
) -> None:
    store = open_replay_store()
    try:
        if finish:
            if expires_at is None or now is None:
                raise ValueError("a processed marker needs an expiry")
            store.finish(namespace, dedupe_key, expires_at, now)
        else:
            store.release(namespace, dedupe_key, token)
    finally:
        release_replay_store(store)


def finish_webhook_delivery(
    namespace: str,
    dedupe_key: str,
    *,
    expires_at: float,
    now: float,
) -> None:
    """Mark a claimed delivery processed until ``expires_at``."""
    _mutate_webhook_replay(
        namespace,
        dedupe_key,
        finish=True,
        expires_at=expires_at,
        now=now,
    )


def release_webhook_delivery(namespace: str, dedupe_key: str, token: str) -> None:
    """Drop an in-flight claim after processing failed, when ``token`` still owns it."""
    _mutate_webhook_replay(namespace, dedupe_key, finish=False, token=token)


def reset_webhook_replay_cache(namespace: str | None = None) -> None:
    """Drop remembered deliveries. Tests call this between cases."""
    store = open_replay_store()
    try:
        store.forget(namespace)
    finally:
        release_replay_store(store)
