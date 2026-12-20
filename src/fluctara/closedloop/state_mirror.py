# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-loop cross-worker state mirror
"""Sealed SQLite WAL mirror keeping per-account closed-loop state consistent across workers.

When an API deployment runs more than one worker process, one worker may host
an account's WebSocket loop while another serves ``GET /api/v1/closedloop/status``,
``GET /api/v1/closedloop/history``, ``POST /api/v1/closedloop/stop``, or a
``PUR-BIOMETRIC`` consent withdrawal. This store mirrors the account's latest
status snapshot and bounded adaptation history in a WAL SQLite database using
``BEGIN IMMEDIATE`` transactions, encrypting payloads at rest through
:mod:`fluctara.db.field_seal`.

Every non-lifecycle update is fenced against the account's monotonic
``revision`` and ``command_generation``, and biometric withdrawal records a
payload-free tombstone barrier (``withdrawn = 1, payload_json = ""``) so no
in-flight worker callback can undo a remote stop or recreate erased state.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import sqlite3
import threading
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fluctara.db import field_seal
from fluctara.platform.sqlite_paths import close_with_owner, ensure_sqlite_parent, init_sqlite_wal

_SCHEMA_DDL: tuple[str, ...] = (
    """CREATE TABLE IF NOT EXISTS closedloop_state (
        account_id TEXT PRIMARY KEY,
        revision INTEGER NOT NULL,
        command_generation INTEGER NOT NULL DEFAULT 0,
        running INTEGER NOT NULL,
        withdrawn INTEGER NOT NULL DEFAULT 0,
        payload_json TEXT NOT NULL,
        updated_at REAL NOT NULL
    )""",
)


@dataclass(frozen=True, slots=True)
class ClosedLoopSnapshot:
    """Authoritative mirrored view of one account's closed-loop coordinator.

    Attributes
    ----------
    revision : int
        Monotonically increasing per-account state revision.
    running : bool
        Whether the account's loop is currently active.
    status : dict[str, Any]
        Status payload matching
        :meth:`~fluctara.closedloop.coordinator.ClosedLoopCoordinator.status`.
    history : list[dict[str, Any]]
        Bounded list of adaptation events matching ``history()``.
    command_generation : int
        Monotonic lifecycle generation incremented on start, stop, and withdrawal.
    """

    revision: int
    running: bool
    status: dict[str, Any]
    history: list[dict[str, Any]]
    command_generation: int = 0


@dataclass(frozen=True, slots=True)
class ClosedLoopBarrier:
    """Authoritative coordination fence metadata for one account row.

    Attributes
    ----------
    revision : int
        Current monotonic state revision committed in SQLite.
    command_generation : int
        Current lifecycle generation committed in SQLite.
    running : bool
        Whether the persisted row currently permits active closed-loop commands.
    withdrawn : bool
        Whether the row represents a payload-free biometric withdrawal barrier.
    """

    revision: int
    command_generation: int
    running: bool
    withdrawn: bool


@dataclass(frozen=True, slots=True)
class MirrorPublishResult:
    """Outcome of an atomic fenced mirror transition.

    Attributes
    ----------
    committed : bool
        ``True`` when the transition was persisted; ``False`` when fenced out by
        a newer revision, a newer lifecycle command, a stop, or a withdrawal barrier.
    revision : int
        Authoritative revision in SQLite after the attempt.
    command_generation : int
        Authoritative lifecycle generation in SQLite after the attempt.
    running : bool
        Authoritative running state in SQLite after the attempt.
    withdrawn : bool
        ``True`` when the account currently holds a biometric withdrawal barrier.
    """

    committed: bool
    revision: int
    command_generation: int
    running: bool
    withdrawn: bool


class ClosedLoopStateMirror:
    """Cross-process sealed store for per-account closed-loop status and history."""

    def __init__(self, db_path: str | Path) -> None:
        """Initialise the SQLite-backed closed-loop state mirror at ``db_path``.

        Parameters
        ----------
        db_path : str | Path
            Filesystem path to the SQLite mirror database, or ``":memory:"`` for
            an isolated in-process shared-cache test database.
        """
        self._db_path = str(db_path)
        self._in_memory = self._db_path == ":memory:"
        self._local = threading.local()
        self._conns_lock = threading.Lock()
        self._conns: list[sqlite3.Connection] = []
        self._account_locks_guard = threading.Lock()
        self._account_locks: dict[str, threading.RLock] = {}
        if self._in_memory:
            self._memory_uri = (
                f"file:fluctara-closedloop-{uuid.uuid4().hex}?mode=memory&cache=shared"
            )
            keeper = sqlite3.connect(
                self._memory_uri, uri=True, timeout=15.0, check_same_thread=False
            )
            keeper.row_factory = sqlite3.Row
            self._ensure_schema(keeper)
            keeper.commit()
            close_with_owner(self, keeper)
            self._conns.append(keeper)
        else:
            ensure_sqlite_parent(self._db_path)
            self._get_conn()

    @staticmethod
    def _ensure_schema(conn: sqlite3.Connection) -> None:
        """Create or upgrade the ``closedloop_state`` table atomically."""
        started_tx = not conn.in_transaction
        if started_tx:
            conn.execute("BEGIN IMMEDIATE")
        try:
            for stmt in _SCHEMA_DDL:
                conn.execute(stmt)
            cols = {
                str(row["name"])
                for row in conn.execute("PRAGMA table_info(closedloop_state)").fetchall()
            }
            for col_name in ("command_generation", "withdrawn"):
                if col_name not in cols:
                    conn.execute(
                        f"ALTER TABLE closedloop_state "
                        f"ADD COLUMN {col_name} INTEGER NOT NULL DEFAULT 0"
                    )
            if started_tx:
                conn.commit()
        except Exception:
            if started_tx:
                conn.rollback()
            raise

    @contextmanager
    def side_effect_guard(self, account_id: str) -> Iterator[None]:
        """Serialise local command side effects against cross-process stop and withdrawal.

        Acquires an in-process per-account re-entrant lock plus, for file-backed
        SQLite stores, a cross-process POSIX ``flock`` on a per-account sidecar
        lock file beside ``db_path``. Both ``request_stop`` / ``delete`` and
        post-publish adaptation application enter this guard so a committed stop
        and a local command application are strictly linearisable across OS
        processes without holding the guard across the pre-commit SQL write.
        Nested use by the same thread on this mirror and account shares
        the outer file lock until the outermost context exits.
        """
        with self._account_locks_guard:
            lock = self._account_locks.get(account_id)
            if lock is None:
                lock = threading.RLock()
                self._account_locks[account_id] = lock
        with lock:
            # A second open would contend with this thread's own flock.
            held: frozenset[str] = getattr(self._local, "held_accounts", frozenset())
            if self._in_memory or account_id in held:
                yield
                return
            acct_digest = hashlib.sha256(account_id.encode("utf-8")).hexdigest()[:24]
            lock_path = f"{self._db_path}.{acct_digest}.guard.lock"
            with open(lock_path, "a+", encoding="utf-8") as handle:
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
                self._local.held_accounts = held | {account_id}
                try:
                    yield
                finally:
                    self._local.held_accounts = held
                    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    @property
    def db_path(self) -> str:
        """Return the configured database path for this mirror."""
        return self._db_path

    def _get_conn(self) -> sqlite3.Connection:
        """Return the current thread's SQLite connection with WAL pragmas active."""
        conn: sqlite3.Connection | None = getattr(self._local, "conn", None)
        if conn is None:
            conn = (
                sqlite3.connect(self._memory_uri, uri=True, timeout=15.0, check_same_thread=False)
                if self._in_memory
                else sqlite3.connect(self._db_path, timeout=15.0, check_same_thread=False)
            )
            conn.row_factory = sqlite3.Row
            if not self._in_memory:
                init_sqlite_wal(conn, ddl=_SCHEMA_DDL)
                conn.execute("BEGIN IMMEDIATE")
                try:
                    self._ensure_schema(conn)
                    conn.commit()
                except Exception:
                    conn.rollback()
                    conn.close()
                    raise
            self._local.conn = conn
            with self._conns_lock:
                close_with_owner(self, conn)
                self._conns.append(conn)
        return conn

    @staticmethod
    def _encode_payload(status: dict[str, Any], history: list[dict[str, Any]]) -> str:
        """Serialise and seal closed-loop state under ``FLUCTARA_PHI_ENCRYPTION_KEY``."""
        raw = json.dumps({"status": status, "history": history}, default=str)
        field_seal.ensure_writable()
        if field_seal.phi_seal_enabled():
            return field_seal.seal(raw)
        return raw

    @staticmethod
    def _decode_payload(stored: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """Unseal and parse one stored closed-loop snapshot payload."""
        plaintext = field_seal.unseal(stored)
        parsed: dict[str, Any] = json.loads(plaintext)
        return dict(parsed["status"]), list(parsed["history"])

    def start_session(
        self,
        account_id: str,
        status: dict[str, Any],
        history: list[dict[str, Any]],
        *,
        generation_floor: int = 0,
    ) -> MirrorPublishResult:
        """Record an explicit session start, advancing revision and command generation.

        This is the sole transition permitted to move a stopped or previously
        withdrawn account into ``running = True``. Advance beyond any generation
        the caller observed before a database restore.
        """
        started_status = {**status, "running": True}
        payload = self._encode_payload(started_status, history)
        now = time.time()
        conn = self._get_conn()
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                "SELECT revision, command_generation FROM closedloop_state WHERE account_id = ?",
                (account_id,),
            ).fetchone()
            next_rev = (int(row["revision"]) + 1) if row is not None else 1
            next_gen = (
                max(generation_floor, int(row["command_generation"]) if row is not None else 0) + 1
            )
            conn.execute(
                "INSERT INTO closedloop_state "
                "(account_id, revision, command_generation, running, withdrawn, "
                "payload_json, updated_at) "
                "VALUES (?, ?, ?, 1, 0, ?, ?) "
                "ON CONFLICT(account_id) DO UPDATE SET "
                "revision = excluded.revision, "
                "command_generation = excluded.command_generation, "
                "running = 1, "
                "withdrawn = 0, "
                "payload_json = excluded.payload_json, "
                "updated_at = excluded.updated_at",
                (account_id, next_rev, next_gen, payload, now),
            )
            conn.commit()
            return MirrorPublishResult(
                committed=True,
                revision=next_rev,
                command_generation=next_gen,
                running=True,
                withdrawn=False,
            )
        except Exception:
            conn.rollback()
            raise

    def publish(
        self,
        account_id: str,
        status: dict[str, Any],
        history: list[dict[str, Any]],
        *,
        expected_revision: int | None = None,
        expected_generation: int | None = None,
        require_running: bool = False,
    ) -> MirrorPublishResult:
        """Persist a fenced snapshot update if no stop, withdrawal, or newer revision intervened.

        Parameters
        ----------
        account_id : str
            Owning account identifier.
        status : dict[str, Any]
            Current status dictionary produced by the coordinator.
        history : list[dict[str, Any]]
            Current bounded adaptation history.
        expected_revision : int | None
            When supplied, commit only if the database revision still matches
            this exact value (``0`` allows initial idle creation only when no row exists).
        expected_generation : int | None
            When supplied, commit only if the database lifecycle generation still
            matches this exact value.
        require_running : bool
            When ``True``, commit only if the persisted row is still running.

        Returns
        -------
        MirrorPublishResult
            Fenced commit outcome and authoritative database state.

        Raises
        ------
        Exception
            The mirror cannot publish the new state.
        """
        payload = self._encode_payload(status, history)
        desired_running = bool(status.get("running", False))
        now = time.time()
        conn = self._get_conn()
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                "SELECT revision, command_generation, running, withdrawn "
                "FROM closedloop_state WHERE account_id = ?",
                (account_id,),
            ).fetchone()
            if row is not None:
                cur_rev = int(row["revision"])
                cur_gen = int(row["command_generation"])
                cur_running = bool(row["running"])
                cur_withdrawn = bool(row["withdrawn"])
                if (
                    cur_withdrawn
                    or (expected_revision is not None and cur_rev != expected_revision)
                    or (expected_generation is not None and cur_gen != expected_generation)
                    or (require_running and not cur_running)
                    or (not cur_running and desired_running)
                ):
                    conn.rollback()
                    return MirrorPublishResult(
                        committed=False,
                        revision=cur_rev,
                        command_generation=cur_gen,
                        running=cur_running,
                        withdrawn=cur_withdrawn,
                    )
                next_rev = cur_rev + 1
                next_gen = cur_gen
            else:
                if (
                    (expected_revision is not None and expected_revision > 0)
                    or (expected_generation is not None and expected_generation > 0)
                    or require_running
                ):
                    conn.rollback()
                    return MirrorPublishResult(
                        committed=False,
                        revision=0,
                        command_generation=0,
                        running=False,
                        withdrawn=False,
                    )
                next_rev = 1
                next_gen = 0
            conn.execute(
                "INSERT INTO closedloop_state "
                "(account_id, revision, command_generation, running, withdrawn, "
                "payload_json, updated_at) "
                "VALUES (?, ?, ?, ?, 0, ?, ?) "
                "ON CONFLICT(account_id) DO UPDATE SET "
                "revision = excluded.revision, "
                "command_generation = excluded.command_generation, "
                "running = excluded.running, "
                "withdrawn = 0, "
                "payload_json = excluded.payload_json, "
                "updated_at = excluded.updated_at",
                (account_id, next_rev, next_gen, int(desired_running), payload, now),
            )
            conn.commit()
            return MirrorPublishResult(
                committed=True,
                revision=next_rev,
                command_generation=next_gen,
                running=desired_running,
                withdrawn=False,
            )
        except Exception:
            conn.rollback()
            raise

    def request_stop(
        self,
        account_id: str,
        fallback_status: dict[str, Any] | None,
    ) -> MirrorPublishResult:
        """Mark ``account_id``'s loop stopped while preserving any recorded history.

        If ``account_id`` already holds a biometric withdrawal barrier, the barrier
        remains empty and withdrawn while advancing revision and generation.
        Passing ``None`` preserves a missing account without writing fallback data.
        """
        with self.side_effect_guard(account_id):
            return self._request_stop_locked(account_id, fallback_status)

    def _request_stop_locked(
        self,
        account_id: str,
        fallback_status: dict[str, Any] | None,
    ) -> MirrorPublishResult:
        now = time.time()
        conn = self._get_conn()
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                "SELECT revision, command_generation, withdrawn, payload_json "
                "FROM closedloop_state WHERE account_id = ?",
                (account_id,),
            ).fetchone()
            if row is not None and bool(row["withdrawn"]):
                next_rev = int(row["revision"]) + 1
                next_gen = int(row["command_generation"]) + 1
                conn.execute(
                    "UPDATE closedloop_state "
                    "SET revision = ?, command_generation = ?, running = 0, "
                    "withdrawn = 1, payload_json = ?, updated_at = ? "
                    "WHERE account_id = ?",
                    (next_rev, next_gen, "", now, account_id),
                )
                conn.commit()
                return MirrorPublishResult(
                    committed=True,
                    revision=next_rev,
                    command_generation=next_gen,
                    running=False,
                    withdrawn=True,
                )
            if row is not None:
                status, history = self._decode_payload(str(row["payload_json"]))
                status["running"] = False
                next_rev = int(row["revision"]) + 1
                next_gen = int(row["command_generation"]) + 1
            else:
                if fallback_status is None:
                    conn.rollback()
                    return MirrorPublishResult(
                        committed=False,
                        revision=0,
                        command_generation=0,
                        running=False,
                        withdrawn=False,
                    )
                status = {**fallback_status, "running": False}
                history = []
                next_rev = 1
                next_gen = 1
            payload = self._encode_payload(status, history)
            conn.execute(
                "INSERT INTO closedloop_state "
                "(account_id, revision, command_generation, running, withdrawn, "
                "payload_json, updated_at) "
                "VALUES (?, ?, ?, 0, 0, ?, ?) "
                "ON CONFLICT(account_id) DO UPDATE SET "
                "revision = excluded.revision, "
                "command_generation = excluded.command_generation, "
                "running = 0, "
                "withdrawn = 0, "
                "payload_json = excluded.payload_json, "
                "updated_at = excluded.updated_at",
                (account_id, next_rev, next_gen, payload, now),
            )
            conn.commit()
            return MirrorPublishResult(
                committed=True,
                revision=next_rev,
                command_generation=next_gen,
                running=False,
                withdrawn=False,
            )
        except Exception:
            conn.rollback()
            raise

    def load_state(
        self, account_id: str
    ) -> tuple[ClosedLoopSnapshot | None, ClosedLoopBarrier | None]:
        """Return both the active snapshot (if any) and coordination barrier for ``account_id``."""
        conn = self._get_conn()
        row = conn.execute(
            "SELECT revision, command_generation, running, withdrawn, payload_json "
            "FROM closedloop_state WHERE account_id = ?",
            (account_id,),
        ).fetchone()
        if row is None:
            return None, None
        rev = int(row["revision"])
        gen = int(row["command_generation"])
        running = bool(row["running"])
        withdrawn = bool(row["withdrawn"])
        barrier = ClosedLoopBarrier(
            revision=rev,
            command_generation=gen,
            running=running,
            withdrawn=withdrawn,
        )
        if withdrawn:
            return None, barrier
        status, history = self._decode_payload(str(row["payload_json"]))
        return (
            ClosedLoopSnapshot(
                revision=rev,
                running=running,
                status=status,
                history=history,
                command_generation=gen,
            ),
            barrier,
        )

    def load(self, account_id: str) -> ClosedLoopSnapshot | None:
        """Return the latest active mirrored snapshot for ``account_id``, or ``None``."""
        snap, _barrier = self.load_state(account_id)
        return snap

    def delete(self, account_id: str) -> bool:
        """Erase mirrored biometric payload and install a withdrawal barrier for ``account_id``.

        Returns ``True`` when active mirrored state was cleared, and ``False`` when no
        active state existed (while still advancing the withdrawal barrier so no stale
        worker update can recreate the withdrawn record).
        """
        with self.side_effect_guard(account_id):
            return self._delete_locked(account_id)

    def _delete_locked(self, account_id: str) -> bool:
        now = time.time()
        conn = self._get_conn()
        conn.execute("BEGIN IMMEDIATE")
        try:
            row = conn.execute(
                "SELECT revision, command_generation, withdrawn "
                "FROM closedloop_state WHERE account_id = ?",
                (account_id,),
            ).fetchone()
            had_active = row is not None and not bool(row["withdrawn"])
            next_rev = (int(row["revision"]) + 1) if row is not None else 1
            next_gen = (int(row["command_generation"]) + 1) if row is not None else 1
            conn.execute(
                "INSERT INTO closedloop_state "
                "(account_id, revision, command_generation, running, withdrawn, "
                "payload_json, updated_at) "
                "VALUES (?, ?, ?, 0, 1, ?, ?) "
                "ON CONFLICT(account_id) DO UPDATE SET "
                "revision = excluded.revision, "
                "command_generation = excluded.command_generation, "
                "running = 0, "
                "withdrawn = 1, "
                "payload_json = excluded.payload_json, "
                "updated_at = excluded.updated_at",
                (account_id, next_rev, next_gen, "", now),
            )
            conn.commit()
            return had_active
        except Exception:
            conn.rollback()
            raise

    def close(self) -> None:
        """Close all SQLite connections held by this mirror."""
        with self._conns_lock:
            conns = list(self._conns)
            self._conns.clear()
        for conn in conns:
            conn.close()
        self._local = threading.local()
