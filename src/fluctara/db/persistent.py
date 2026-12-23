# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Persistent
"""PersistentEngineMixin — drop-in replacement for in-memory dicts.

Engines inherit this mixin and call _store / _load / _delete / _list_entities
instead of reading/writing self._dict[key]. Data goes to the GenericStore table.
When no DB session is provided, falls back to in-memory storage so tests and
CLI usage work without a database.

Database-backed atomic mutations (``_mutate`` and ``_store_if_absent``) coordinate
across processes through an optimistic ``version`` compare-and-set column and
``INSERT ... ON CONFLICT DO NOTHING`` on both SQLite and PostgreSQL, pairing
writes on SQLite with ``BEGIN IMMEDIATE`` to avoid deferred-upgrade lock
deadlocks. Process-local stripe locks remain as leaf-lock guards for in-process
threads and the ``db=None`` fallback.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime
from types import TracebackType
from typing import Any

from sqlalchemy import func, text, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from fluctara.db import field_seal
from fluctara.db.models import GenericStore

# Dialect-specific INSERT constructors that share the ``on_conflict_do_update``
# and ``on_conflict_do_nothing`` APIs (both expose ``stmt.excluded``). Statement
# construction needs no driver, so the postgresql import is safe without psycopg
# installed.
_UPSERT_INSERT_BY_DIALECT: dict[str, Callable[..., Any]] = {
    "sqlite": sqlite_insert,
    "postgresql": postgresql_insert,
}

#: Default maximum compare-and-set attempts for database-backed ``_mutate`` and
#: ``_store_if_absent`` before raising :class:`ConcurrentMutationError`.
DEFAULT_MUTATION_MAX_RETRIES: int = 32

# Start pacing persistent conflicts once the ordinary jittered backoff saturates.
_BACKOFF_STEPS = 8


class ConcurrentMutationError(RuntimeError):
    """Database-backed mutation conflicted across every bounded retry attempt.

    Raised by :meth:`PersistentEngineMixin._mutate` or
    :meth:`PersistentEngineMixin._store_if_absent` when concurrent writers keep
    changing or recreating the same entity past ``max_retries``. The error
    message intentionally omits entity identifiers and payloads so it stays safe
    near caller boundaries.
    """


class NestedStripeLockError(RuntimeError):
    """A thread that holds a mutation stripe lock asked for another one.

    Stripe locks are leaf locks. They are not reentrant, and two keys can share
    a stripe, so a nested acquisition hangs whenever the two keys hash to the
    same stripe; nesting different stripes in opposite orders can also deadlock
    two threads. :class:`StripeLock` therefore refuses every nested acquisition
    in the same thread, whichever stripes are involved, so the fault shows up on
    the first call instead of as a rare hang in production.
    """


class StripeLock:
    """One process-wide mutation stripe; a context manager that refuses nesting.

    It wraps a non-reentrant :class:`threading.Lock`. Entering it while the
    current thread already holds any stripe raises
    :class:`NestedStripeLockError` before waiting, so the caller fails at once
    and the held stripe is released by its own ``with`` block. Other threads
    wait for the stripe as before.
    """

    __slots__ = ("_index", "_lock")

    # Which stripe the current thread holds, shared by every stripe so a thread
    # holding stripe A is refused stripe B as well as stripe A.
    _held = threading.local()

    def __init__(self, index: int) -> None:
        """Select the process-wide lock stripe by index.

        Parameters
        ----------
        index : int
            Position of this stripe in the mixin's stripe array, quoted in the
            error message (entity keys are not, since they can name an account).
        """
        self._index = index
        self._lock = threading.Lock()

    def __enter__(self) -> StripeLock:
        """Acquire the stripe, refusing a thread that already holds one.

        Returns
        -------
        StripeLock
            Lock held for the duration of the context.

        Raises
        ------
        NestedStripeLockError
            If the current thread already holds a stripe lock.
        """
        held: StripeLock | None = getattr(StripeLock._held, "stripe", None)
        if held is not None:
            raise NestedStripeLockError(
                f"mutation stripe {self._index} requested while this thread holds "
                f"stripe {held._index}; stripe locks are leaf locks, so release "
                "the held one before taking another"
            )
        self._lock.acquire()
        StripeLock._held.stripe = self
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Release the stripe and clear the thread's held marker."""
        StripeLock._held.stripe = None
        self._lock.release()


def _conflict_backoff_seconds(attempt: int) -> float:
    """Return a tiny bounded PID-decorrelated delay after a version conflict.

    Parameters
    ----------
    attempt : int
        Zero-based retry index.

    Returns
    -------
    float
        Sleep duration in seconds, capped below five milliseconds.
    """
    base = 0.0004 * min(attempt + 1, _BACKOFF_STEPS)
    jitter = ((time.perf_counter_ns() ^ os.getpid()) % 1000) / 1_000_000.0
    return base + jitter


class PersistentEngineMixin:
    """Mixin that gives any engine persistent storage via GenericStore.

    Usage:
        class MyEngine(PersistentEngineMixin):
            _engine_name = "my_engine"

            def __init__(self, db: Session | None = None):
                self._init_persistent(db)

            def create_item(self, item_id: str, data: dict) -> dict:
                self._store("item", item_id, data)
                return data

            def get_item(self, item_id: str) -> dict | None:
                return self._load("item", item_id)
    """

    _engine_name: str = "unknown"

    # Opt-in AES-GCM sealing of the stored ``data_json`` for PHI-bearing stores.
    # Default off, so the ~55 existing GenericStore-backed engines are byte-for-
    # byte unchanged; a store that holds protected health information sets this
    # to ``True`` and its payloads are encrypted at rest (see
    # :mod:`fluctara.db.field_seal`). Sealing applies only to the DB backend —
    # the ``db=None`` in-memory fallback keeps plain dicts for tests/CLI.
    _seal_at_rest: bool = False

    # First key of the PostgreSQL advisory lock taken by :meth:`reserve_account`.
    # A store that calls it sets its own number, so that two stores never wait
    # for each other.
    _account_namespace: int

    # Bounded lock striping for atomic read-modify-write within a single process
    # and in the ``db=None`` fallback. Cross-process serialisation is enforced by
    # database-level optimistic version compare-and-set plus ``BEGIN IMMEDIATE``
    # writes on SQLite. Because keys share stripes, a thread must never hold two:
    # StripeLock refuses a nested acquisition with NestedStripeLockError.
    _MUTATION_STRIPES: int = 64
    _mutation_locks: tuple[StripeLock, ...] = tuple(
        StripeLock(index) for index in range(_MUTATION_STRIPES)
    )

    def _init_persistent(self, db: Session | None = None) -> None:
        self._db: Session | None = db
        self._mem: dict[str, dict[str, Any]] = {}
        # Owner per in-memory key, kept separate from the payload so the no-DB
        # fallback scopes ``_list_entities``/``_count_entities`` by owner exactly
        # like the GenericStore.user_id column — the payload need not carry it.
        self._mem_owner: dict[str, str | None] = {}
        self._mem_lock = threading.RLock()
        # None is the unfiltered total, including records without an owner.
        self._mem_counts: Counter[tuple[str, str | None]] = Counter()

    def _adjust_memory_counts(self, key: str, owner: str | None, delta: int) -> None:
        """Maintain the same first-component prefix used by in-memory listings."""
        kind = key.partition(":")[0]
        for scope in (None,) if owner is None else (None, owner):
            bucket = (kind, scope)
            self._mem_counts[bucket] += delta
            if self._mem_counts[bucket] == 0:
                del self._mem_counts[bucket]

    def _remove_from_memory(self, key: str) -> bool:
        """Remove an existing entry and its counts under the caller's memory lock."""
        if key not in self._mem:
            return False
        self._adjust_memory_counts(key, self._mem_owner.pop(key), -1)
        del self._mem[key]
        return True

    def _commit(self) -> None:
        """Commit, rolling back on failure so the session stays usable mid-request."""
        assert self._db is not None
        try:
            self._db.commit()
        except Exception:
            self._db.rollback()
            raise

    def _has_uncommitted_writes(self) -> bool:
        """Return whether the session holds pending ORM writes or an open SQLite write txn."""
        assert self._db is not None
        if self._db.new or self._db.dirty or self._db.deleted:
            return True
        if self._db.in_transaction() and self._db.get_bind().dialect.name == "sqlite":
            dbapi_conn = self._db.connection().connection.dbapi_connection
            return bool(dbapi_conn is not None and getattr(dbapi_conn, "in_transaction", False))
        return False

    def _release_clean_read_transaction(self) -> None:
        """Close an idle read transaction when the session holds no uncommitted writes."""
        assert self._db is not None
        if self._db.in_transaction() and not self._has_uncommitted_writes():
            self._db.rollback()

    def _begin_immediate_if_sqlite(self) -> bool:
        """Acquire SQLite's reserved write lock before DML when no write txn is open.

        PostgreSQL relies on row-level MVCC locking plus conditional optimistic
        updates, so this is a no-op outside SQLite.

        Returns
        -------
        bool
            ``True`` when ``BEGIN IMMEDIATE`` was issued on the connection,
            otherwise ``False``.
        """
        assert self._db is not None
        if self._db.get_bind().dialect.name != "sqlite":
            return False
        self._release_clean_read_transaction()
        conn = self._db.connection()
        dbapi_conn = conn.connection.dbapi_connection
        if dbapi_conn is not None and not getattr(dbapi_conn, "in_transaction", False):
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            return True
        return False

    def reserve_account(self, user_id: str) -> None:
        """Hold one account's writer in this store until the transaction ends.

        A writer that takes the reservation before it checks a permission, and an
        erasure that takes it before it looks for records, cannot pass each other:
        whatever was admitted is stored before the erasure reads. SQLite reserves
        the writer of the whole database, PostgreSQL one advisory lock for each
        store and account. Commit or rollback releases both, so an erasure that finds
        nothing to change still has to commit.

        Parameters
        ----------
        user_id : str
            Account whose records the caller is about to add or erase.
        """
        assert self._db is not None
        if self._db.get_bind().dialect.name == "sqlite":
            self._begin_immediate_if_sqlite()
        else:
            self._db.execute(
                text("SELECT pg_advisory_xact_lock(:namespace, hashtext(:subject))"),
                {"namespace": self._account_namespace, "subject": user_id},
            )

    def _encode_payload(self, data: dict[str, Any]) -> str:
        """Serialise ``data`` for ``data_json``, sealing PHI stores at rest.

        Non-PHI stores (``_seal_at_rest`` False, the default) get plain JSON, so
        their on-disk representation is unchanged. A PHI store fails closed in
        production when no key is configured, then seals when a key is present and
        otherwise stores plaintext (the dev/test default).
        """
        raw = json.dumps(data, default=str)
        if not self._seal_at_rest:
            return raw
        field_seal.ensure_writable()
        if field_seal.phi_seal_enabled():
            return field_seal.seal(raw)
        return raw

    def _decode_payload(self, stored: str) -> dict[str, Any]:
        """Inverse of :meth:`_encode_payload`: unseal a PHI store, then parse JSON.

        For a PHI store :func:`field_seal.unseal` transparently handles both
        sealed (``phi1:``) and plaintext rows, so a rollout reads mixed data
        without a migration pass. Non-PHI stores parse the plaintext directly.
        """
        plaintext = field_seal.unseal(stored) if self._seal_at_rest else stored
        result: dict[str, Any] = json.loads(plaintext)
        return result

    def _store(
        self,
        entity_type: str,
        entity_id: str,
        data: dict[str, Any],
        user_id: str | None = None,
    ) -> None:
        """Persist an entity via an atomic upsert; in-memory fallback otherwise.

        A single ``INSERT ... ON CONFLICT (engine, entity_type, entity_id) DO
        UPDATE`` collapses concurrent writers to one row, replacing the prior
        query-then-add that let two requests both miss the lookup and insert
        duplicate rows. Updates increment ``GenericStore.version`` so concurrent
        optimistic :meth:`_mutate` callers always observe the change. An omitted
        ``user_id`` keeps the stored owner. A clean SQLite session retries
        a busy writer reservation once, before issuing any SQL that changes data.
        A caller with pending changes retains control of its own transaction.

        Parameters
        ----------
        entity_type : str
            Logical kind of the entity within this engine.
        entity_id : str
            Identifier unique per ``(engine, entity_type)``.
        data : dict[str, Any]
            JSON-serialisable payload stored as the entity state.
        user_id : str | None
            Owning account; ``None`` preserves any existing owner on update.
        """
        if self._db is not None:
            payload = self._encode_payload(data)
            if self._db.in_transaction() and self._has_uncommitted_writes():
                self._begin_immediate_if_sqlite()
            elif not self._acquire_mutation_writer(retry_busy=True):
                time.sleep(_conflict_backoff_seconds(0))
                self._acquire_mutation_writer(retry_busy=False)
            stmt = self._upsert_insert()(GenericStore).values(
                engine=self._engine_name,
                entity_type=entity_type,
                entity_id=entity_id,
                user_id=user_id,
                data_json=payload,
                version=1,
            )
            stmt = stmt.on_conflict_do_update(
                index_elements=["engine", "entity_type", "entity_id"],
                set_={
                    "data_json": payload,
                    "user_id": func.coalesce(stmt.excluded.user_id, GenericStore.user_id),
                    "version": GenericStore.version + 1,
                    "updated_at": datetime.now(UTC),
                },
            )
            self._db.execute(stmt)
            self._commit()
        else:
            key = f"{entity_type}:{entity_id}"
            with self._mem_lock:
                # An omitted owner on an upsert preserves the existing one.
                previous = self._mem_owner.get(key)
                owner = previous if user_id is None else user_id
                if key not in self._mem:
                    self._adjust_memory_counts(key, owner, 1)
                elif owner != previous:
                    self._adjust_memory_counts(key, previous, -1)
                    self._adjust_memory_counts(key, owner, 1)
                self._mem_owner[key] = owner
                self._mem[key] = data

    def _upsert_insert(self) -> Callable[..., Any]:
        """Return the ``INSERT`` constructor matching the session's dialect.

        Returns
        -------
        Callable[..., Any]
            Insert constructor for the active database dialect.

        Raises
        ------
        RuntimeError
            If the bound database dialect has no upsert mapping — an honest
            boundary instead of silently emitting SQLite syntax at a foreign
            database.
        """
        if self._db is None:
            raise RuntimeError("GenericStore upsert requires a database session")
        dialect = self._db.get_bind().dialect.name
        try:
            return _UPSERT_INSERT_BY_DIALECT[dialect]
        except KeyError:
            raise RuntimeError(
                f"GenericStore upsert supports sqlite and postgresql, not '{dialect}'"
            ) from None

    def _key_lock(self, entity_type: str, entity_id: str) -> StripeLock:
        """Return the stripe lock guarding one entity key.

        Use it only as ``with self._key_lock(...):``, and call nothing inside
        that takes another stripe (``_mutate``, ``_store_if_absent`` or another
        ``_key_lock``): the nested acquisition raises
        :class:`NestedStripeLockError`.

        Parameters
        ----------
        entity_type : str
            Together with ``_engine_name`` they identify the entity; the same
            triple always maps to the same lock so its mutations serialise.
        entity_id : str
            Together with ``_engine_name`` they identify the entity; the same
            triple always maps to the same lock so its mutations serialise.

        Returns
        -------
        StripeLock
            One of the fixed :data:`_MUTATION_STRIPES` process-wide locks.
        """
        name = f"{self._engine_name}:{entity_type}:{entity_id}"
        return self._mutation_locks[hash(name) % self._MUTATION_STRIPES]

    def _authoritative_row(self, entity_type: str, entity_id: str) -> GenericStore | None:
        """Read the committed ``GenericStore`` row bypassing session caches."""
        assert self._db is not None
        self._db.expire_all()
        return (
            self._db.query(GenericStore)
            .populate_existing()
            .filter(
                GenericStore.engine == self._engine_name,
                GenericStore.entity_type == entity_type,
                GenericStore.entity_id == entity_id,
            )
            .first()
        )

    def _authoritative_load(self, entity_type: str, entity_id: str) -> dict[str, Any] | None:
        """Load an entity bypassing the session's identity-map cache.

        Inside a read-modify-write the prior :meth:`_store` commits via a Core
        upsert that does not refresh the ORM identity map, and the session keeps
        objects unexpired after commit. Expiring first forces the query to read
        the committed truth, so a reused session cannot mutate a stale copy and
        lose a concurrent writer's increment.
        """
        if self._db is not None:
            row = self._authoritative_row(entity_type, entity_id)
            return self._decode_payload(row.data_json) if row is not None else None
        return self._load(entity_type, entity_id)

    def _insert_if_absent_db(
        self,
        entity_type: str,
        entity_id: str,
        data: dict[str, Any],
        user_id: str | None = None,
    ) -> bool:
        """Insert a new row at version one and distinguish a conflict from a first write.

        PostgreSQL returns the new identifier only if the insert succeeded.
        SQLite reports the affected row count directly.

        Parameters
        ----------
        entity_type : str
            Record kind used to scope the entity key.
        entity_id : str
            Key identifying the stored entity.
        data : dict[str, Any]
            Fields supplied for the record.
        user_id : str | None
            Account identifier used to scope the operation.

        Returns
        -------
        bool
            ``True`` when this call inserted the row, ``False`` when a row with
            the same logical key already existed.
        """
        assert self._db is not None
        payload = self._encode_payload(data)
        self._begin_immediate_if_sqlite()
        stmt = (
            self._upsert_insert()(GenericStore)
            .values(
                engine=self._engine_name,
                entity_type=entity_type,
                entity_id=entity_id,
                user_id=user_id,
                data_json=payload,
                version=1,
            )
            .on_conflict_do_nothing(
                index_elements=["engine", "entity_type", "entity_id"],
            )
        )
        if self._db.get_bind().dialect.name == "postgresql":
            # With implicit RETURNING psycopg can report -1 for both outcomes.
            # Treating a committed insert as a conflict replays the first append.
            inserted = self._db.scalar(stmt.returning(GenericStore.id)) is not None
        else:
            result = self._db.execute(stmt)
            inserted = int(getattr(result, "rowcount", 0)) == 1
        self._commit()
        return inserted

    def _store_if_absent(
        self,
        entity_type: str,
        entity_id: str,
        data: dict[str, Any],
        user_id: str | None = None,
        *,
        max_retries: int = DEFAULT_MUTATION_MAX_RETRIES,
    ) -> dict[str, Any]:
        """Return the stored entity, inserting ``data`` only when none exists.

        Get-or-create that never clobbers a concurrently created row across
        threads or worker processes: database-backed inserts use atomic
        ``INSERT ... ON CONFLICT DO NOTHING`` paired with ``BEGIN IMMEDIATE`` on
        SQLite, retrying within ``max_retries`` if a concurrent delete races the
        readback.

        Parameters
        ----------
        entity_type : str
            Identify the entity within this engine.
        entity_id : str
            Identify the entity within this engine.
        data : dict[str, Any]
            Initial state used only when the entity is absent.
        user_id : str | None
            Owner forwarded on insert.
        max_retries : int
            Bounded retry limit if a concurrent writer deletes the winning row
            between conflict detection and readback.

        Returns
        -------
        dict[str, Any]
            The pre-existing entity, or ``data`` when it was just inserted.

        Raises
        ------
        ConcurrentMutationError
            If concurrent create/delete races persist past ``max_retries``.
        ValueError
            If ``max_retries`` is less than 1.

        Notes
        -----
        ``NestedStripeLockError`` — If the calling thread already holds a stripe lock.
        """
        if max_retries < 1:
            raise ValueError("max_retries must be at least 1")
        with self._key_lock(entity_type, entity_id):
            if self._db is None:
                existing = self._authoritative_load(entity_type, entity_id)
                if existing is not None:
                    return existing
                self._store(entity_type, entity_id, data, user_id=user_id)
                return data
            for attempt in range(max_retries):
                existing = self._authoritative_load(entity_type, entity_id)
                if existing is not None:
                    self._release_clean_read_transaction()
                    return existing
                if self._insert_if_absent_db(entity_type, entity_id, data, user_id=user_id):
                    return data
                time.sleep(_conflict_backoff_seconds(attempt))
            raise ConcurrentMutationError(
                f"concurrent entity creation conflict after {max_retries} attempts"
            )

    def _acquire_mutation_writer(self, *, retry_busy: bool) -> bool:
        """Return false only for a retryable busy SQLite BEGIN before any DML.

        Never replay a callback after a failed write or commit. A failed BEGIN
        leaves a logical SQLAlchemy transaction that must be discarded before
        another attempt can read a fresh version.
        """
        try:
            self._begin_immediate_if_sqlite()
        except OperationalError as exc:
            if exc.statement != "BEGIN IMMEDIATE" or not isinstance(
                exc.orig, sqlite3.OperationalError
            ):
                raise
            assert self._db is not None
            self._db.rollback()
            if not retry_busy or getattr(exc.orig, "sqlite_errorcode", None) != sqlite3.SQLITE_BUSY:
                raise
            return False
        return True

    def _mutate(
        self,
        entity_type: str,
        entity_id: str,
        mutate: Callable[[dict[str, Any]], dict[str, Any] | None],
        *,
        user_id: str | None = None,
        create_default: Callable[[], dict[str, Any]] | None = None,
        max_retries: int = DEFAULT_MUTATION_MAX_RETRIES,
    ) -> dict[str, Any] | None:
        """Atomically read-modify-write one entity across threads and processes.

        A separate :meth:`_load` then :meth:`_store` is lost-update prone: two
        callers in the same or different worker processes can both read the same
        state, mutate independently, and the second write silently discards the
        first. Database-backed ``_mutate`` closes that window with an optimistic
        compare-and-set on ``GenericStore.version`` (plus ``ON CONFLICT DO
        NOTHING`` on first creation and ``BEGIN IMMEDIATE`` writes on SQLite).
        Version conflicts reload fresh committed state and retry up to
        ``max_retries`` times before raising :class:`ConcurrentMutationError`.

        On SQLite, a busy writer acquisition can consume one retry from the
        same budget. Sustained version conflicts back off in proportion to the
        observed attempt time, with no writer reservation across the callback.

        The ``mutate`` callback runs while the process-local stripe lock is held,
        so it must not take another stripe: a nested ``_mutate``,
        ``_store_if_absent`` or ``_key_lock`` raises
        :class:`NestedStripeLockError` and nothing is written.

        Parameters
        ----------
        entity_type : str
            Identify the entity within this engine.
        entity_id : str
            Identify the entity within this engine.
        mutate : Callable[[dict[str, Any]], dict[str, Any] | None]
            Callback receiving the current entity (in-place mutation is fine; it
            may run more than once on a cross-process version conflict, so it
            should be side-effect free). It returns the mapping to persist, or
            ``None`` to abort without writing — used to reject an operation
            based on live state, e.g. a full group session or a wrong host.
        user_id : str | None
            Owner forwarded on persistence; ``None`` preserves the stored owner.
        create_default : Callable[[], dict[str, Any]] | None
            Builds the initial entity when none exists. When omitted and the
            entity is absent, ``_mutate`` returns ``None`` without calling
            ``mutate`` (the not-found contract of the mutating lookups).
        max_retries : int
            Maximum optimistic compare-and-set attempts for database-backed
            mutations before raising :class:`ConcurrentMutationError`.

        Returns
        -------
        dict[str, Any] | None
            The persisted entity, or ``None`` when the entity was absent with
            no default, or ``mutate`` aborted.

        Raises
        ------
        ConcurrentMutationError
            If concurrent writers conflict on every attempt up to
            ``max_retries``.
        ValueError
            If ``max_retries`` is less than 1.

        Notes
        -----
        ``NestedStripeLockError`` — If the calling thread already holds a stripe lock,
        or ``mutate`` takes one.
        """
        if max_retries < 1:
            raise ValueError("max_retries must be at least 1")
        with self._key_lock(entity_type, entity_id):
            if self._db is None:
                return self._mutate_in_memory(
                    entity_type, entity_id, mutate, user_id=user_id, create_default=create_default
                )

            retried_busy = False
            for attempt in range(max_retries):
                started = time.monotonic() if attempt + 1 >= _BACKOFF_STEPS else None
                row = self._authoritative_row(entity_type, entity_id)
                if row is None:
                    self._release_clean_read_transaction()
                    if create_default is None:
                        return None
                    updated = mutate(create_default())
                    if updated is None:
                        return None
                    if self._insert_if_absent_db(entity_type, entity_id, updated, user_id=user_id):
                        return updated
                    time.sleep(_conflict_backoff_seconds(attempt))
                    continue

                row_id = row.id
                expected_version = row.version
                current = self._decode_payload(row.data_json)
                self._release_clean_read_transaction()

                updated = mutate(current)
                if updated is None:
                    return None

                payload = self._encode_payload(updated)
                if not self._acquire_mutation_writer(
                    retry_busy=not retried_busy and attempt + 1 < max_retries
                ):
                    retried_busy = True
                    time.sleep(_conflict_backoff_seconds(attempt))
                    continue
                values: dict[str, Any] = {
                    "data_json": payload,
                    "version": expected_version + 1,
                    "updated_at": datetime.now(UTC),
                }
                if user_id is not None:
                    values["user_id"] = user_id
                result = self._db.execute(
                    update(GenericStore)
                    .where(
                        GenericStore.id == row_id,
                        GenericStore.version == expected_version,
                    )
                    .values(**values)
                    .execution_options(synchronize_session=False)
                )
                if int(getattr(result, "rowcount", 0)) == 1:
                    self._commit()
                    return updated
                self._db.rollback()
                time.sleep(self._version_conflict_delay(attempt, started))

            raise ConcurrentMutationError(
                f"concurrent mutation conflict after {max_retries} attempts"
            )

    def _mutate_in_memory(
        self,
        entity_type: str,
        entity_id: str,
        mutate: Callable[[dict[str, Any]], dict[str, Any] | None],
        *,
        user_id: str | None,
        create_default: Callable[[], dict[str, Any]] | None,
    ) -> dict[str, Any] | None:
        """Read, mutate and store one entity of the in-memory backend.

        The caller holds the entity's stripe lock, which already serialises every
        writer of this process; the in-memory store has no other process to race.

        Parameters
        ----------
        entity_type : str
            Identify the entity within this engine.
        entity_id : str
            Identify the entity within this engine.
        mutate : Callable[[dict[str, Any]], dict[str, Any] | None]
            Callback returning the mapping to persist, or ``None`` to abort.
        user_id : str | None
            Owner forwarded on persistence; ``None`` preserves the stored owner.
        create_default : Callable[[], dict[str, Any]] | None
            Builds the initial entity when none exists.

        Returns
        -------
        dict[str, Any] | None
            The stored entity, or ``None`` when it was absent with no default or
            ``mutate`` aborted.
        """
        current = self._load(entity_type, entity_id)
        if current is None:
            if create_default is None:
                return None
            current = create_default()
        updated = mutate(current)
        if updated is None:
            return None
        self._store(entity_type, entity_id, updated, user_id=user_id)
        return updated

    def _version_conflict_delay(self, attempt: int, started: float | None) -> float:
        """Return the pause before retrying after a lost compare-and-set.

        A fixed millisecond delay can repeatedly chase the next writer. From the
        backoff step on, SQLite adds up to 50 ms in proportion to the observed
        attempt time, so competing transactions can finish without holding SQLite.

        Parameters
        ----------
        attempt : int
            Zero-based attempt that just lost its version check.
        started : float | None
            ``time.monotonic()`` at the start of the attempt, or ``None`` before
            the backoff step.

        Returns
        -------
        float
            Seconds to sleep before the next attempt.
        """
        delay = _conflict_backoff_seconds(attempt)
        assert self._db is not None
        if started is not None and self._db.get_bind().dialect.name == "sqlite":
            delay += min(0.05, 2 * (time.monotonic() - started))
        return delay

    def _load(self, entity_type: str, entity_id: str) -> dict[str, Any] | None:
        """Load an entity by type and ID."""
        if self._db is not None:
            row = (
                self._db.query(GenericStore)
                .filter(
                    GenericStore.engine == self._engine_name,
                    GenericStore.entity_type == entity_type,
                    GenericStore.entity_id == entity_id,
                )
                .first()
            )
            return self._decode_payload(row.data_json) if row else None
        key = f"{entity_type}:{entity_id}"
        return self._mem.get(key)

    def _load_owned(self, entity_type: str, entity_id: str, user_id: str) -> dict[str, Any] | None:
        """Load an entity only if ``user_id`` owns it, else ``None``.

        Owner-scoped read that folds a foreign owner into the same ``None`` a
        missing id returns, so a caller cannot tell another account's record
        apart from a non-existent one (no existence oracle over the store). The
        owner is matched on the ``GenericStore.user_id`` column, never on the
        JSON payload, so the returned wire dict is byte-identical to
        :meth:`_load`. The in-memory fallback consults ``_mem_owner``, which
        mirrors that column.

        Parameters
        ----------
        entity_type : str
            Identify the entity within this engine.
        entity_id : str
            Identify the entity within this engine.
        user_id : str
            The account that must own the row for it to be returned.

        Returns
        -------
        dict[str, Any] | None
            Owned record or ``None`` when no accessible record matches.
        """
        if self._db is not None:
            row = (
                self._db.query(GenericStore)
                .filter(
                    GenericStore.engine == self._engine_name,
                    GenericStore.entity_type == entity_type,
                    GenericStore.entity_id == entity_id,
                    GenericStore.user_id == user_id,
                )
                .first()
            )
            return self._decode_payload(row.data_json) if row else None
        key = f"{entity_type}:{entity_id}"
        with self._mem_lock:
            if self._mem_owner.get(key) != user_id:
                return None
            return self._mem.get(key)

    def _delete(self, entity_type: str, entity_id: str) -> bool:
        """Delete an entity."""
        if self._db is not None:
            row = (
                self._db.query(GenericStore)
                .filter(
                    GenericStore.engine == self._engine_name,
                    GenericStore.entity_type == entity_type,
                    GenericStore.entity_id == entity_id,
                )
                .first()
            )
            if row is None:
                return False
            self._db.delete(row)
            self._commit()
            return True
        key = f"{entity_type}:{entity_id}"
        with self._mem_lock:
            return self._remove_from_memory(key)

    def _delete_owned(self, entity_type: str, entity_id: str, user_id: str) -> bool:
        """Delete an entity only if ``user_id`` owns it, else return ``False``.

        Owner-scoped delete: a foreign or missing id both yield ``False`` (no
        cross-account destruction, and the two are indistinguishable at the
        boundary). Ownership is matched on the ``GenericStore.user_id`` column
        (in-memory fallback: ``_mem_owner``), the same column
        :meth:`_load_owned` reads.
        """
        if self._db is not None:
            row = (
                self._db.query(GenericStore)
                .filter(
                    GenericStore.engine == self._engine_name,
                    GenericStore.entity_type == entity_type,
                    GenericStore.entity_id == entity_id,
                    GenericStore.user_id == user_id,
                )
                .first()
            )
            if row is None:
                return False
            self._db.delete(row)
            self._commit()
            return True
        key = f"{entity_type}:{entity_id}"
        with self._mem_lock:
            if self._mem_owner.get(key) != user_id:
                return False
            return self._remove_from_memory(key)

    def _list_entities(
        self,
        entity_type: str,
        user_id: str | None = None,
        limit: int | None = 100,
    ) -> list[dict[str, Any]]:
        """List all entities of a given type, optionally filtered by user.

        Parameters
        ----------
        entity_type : str
            Logical kind of the entity within this engine.
        user_id : str | None
            When given, only entities owned by this account (matched on the
            ``GenericStore.user_id`` column) are returned.
        limit : int | None
            Maximum number of entities to return. Pass ``None`` for an
            unbounded listing — required wherever a silent cap would be a
            correctness bug (e.g. a GDPR delete cascade or a statistic whose
            sample must cover every recorded row).

        Returns
        -------
        list[dict[str, Any]]
            Records matching the requested entity type and account.
        """
        if self._db is not None:
            q = self._db.query(GenericStore).filter(
                GenericStore.engine == self._engine_name,
                GenericStore.entity_type == entity_type,
            )
            if user_id is not None:
                q = q.filter(GenericStore.user_id == user_id)
            rows = q.order_by(GenericStore.created_at.desc()).limit(limit).all()
            return [self._decode_payload(r.data_json) for r in rows]
        prefix = f"{entity_type}:"
        results = []
        with self._mem_lock:
            for k, v in self._mem.items():
                if k.startswith(prefix):
                    if user_id is not None and self._mem_owner.get(k) != user_id:
                        continue
                    results.append(v)
        return results[:limit]

    def _count_entities(self, entity_type: str, user_id: str | None = None) -> int:
        """Count entities of a given type."""
        if self._db is not None:
            q = self._db.query(GenericStore).filter(
                GenericStore.engine == self._engine_name,
                GenericStore.entity_type == entity_type,
            )
            if user_id is not None:
                q = q.filter(GenericStore.user_id == user_id)
            return int(q.count())
        with self._mem_lock:
            if ":" not in entity_type:
                return self._mem_counts[entity_type, user_id]
            # Composite prefixes can also match part of a stored identifier.
            prefix = f"{entity_type}:"
            return sum(
                key.startswith(prefix) and (user_id is None or owner == user_id)
                for key, owner in self._mem_owner.items()
            )
