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
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from datetime import UTC, datetime
from types import TracebackType
from typing import Any

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from fluctara.db import field_seal
from fluctara.db.models import GenericStore

# Dialect-specific INSERT constructors that share the ``on_conflict_do_update``
# API (both expose ``stmt.excluded``). Statement construction needs no driver,
# so the postgresql import is safe without psycopg installed.
_UPSERT_INSERT_BY_DIALECT: dict[str, Callable[..., Any]] = {
    "sqlite": sqlite_insert,
    "postgresql": postgresql_insert,
}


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

    Parameters
    ----------
    index:
        Position of this stripe in the mixin's stripe array, quoted in the
        error message (entity keys are not, since they can name an account).
    """

    __slots__ = ("_index", "_lock")

    # Which stripe the current thread holds, shared by every stripe so a thread
    # holding stripe A is refused stripe B as well as stripe A.
    _held = threading.local()

    def __init__(self, index: int) -> None:
        self._index = index
        self._lock = threading.Lock()

    def __enter__(self) -> StripeLock:
        """Acquire the stripe, refusing a thread that already holds one.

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

    # Bounded lock striping for atomic read-modify-write. The array is a class
    # attribute so every engine instance (one is built per request) shares the
    # same locks within the process; the key includes ``_engine_name`` so the
    # gamification and community stores do not collide on identifiers. Distinct
    # keys may share a stripe (harmless extra serialisation), but a given key
    # always maps to one lock, which is what serialises its mutations. Because
    # keys share stripes, a thread must never hold two: StripeLock refuses a
    # nested acquisition with NestedStripeLockError.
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

    def _commit(self) -> None:
        """Commit, rolling back on failure so the session stays usable mid-request."""
        assert self._db is not None
        try:
            self._db.commit()
        except Exception:
            self._db.rollback()
            raise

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
        duplicate rows. An omitted ``user_id`` keeps the stored owner.

        Parameters
        ----------
        entity_type:
            Logical kind of the entity within this engine.
        entity_id:
            Identifier unique per ``(engine, entity_type)``.
        data:
            JSON-serialisable payload stored as the entity state.
        user_id:
            Owning account; ``None`` preserves any existing owner on update.
        """
        if self._db is not None:
            payload = self._encode_payload(data)
            stmt = self._upsert_insert()(GenericStore).values(
                engine=self._engine_name,
                entity_type=entity_type,
                entity_id=entity_id,
                user_id=user_id,
                data_json=payload,
            )
            stmt = stmt.on_conflict_do_update(
                index_elements=["engine", "entity_type", "entity_id"],
                set_={
                    "data_json": payload,
                    "user_id": func.coalesce(stmt.excluded.user_id, GenericStore.user_id),
                    "updated_at": datetime.now(UTC),
                },
            )
            self._db.execute(stmt)
            self._commit()
        else:
            key = f"{entity_type}:{entity_id}"
            self._mem[key] = data
            # Mirror the upsert's COALESCE: an omitted user_id keeps the owner
            # already recorded for this key rather than clearing it.
            if user_id is not None or key not in self._mem_owner:
                self._mem_owner[key] = user_id

    def _upsert_insert(self) -> Callable[..., Any]:
        """Return the ``INSERT`` constructor matching the session's dialect.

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
        entity_type, entity_id:
            Together with ``_engine_name`` they identify the entity; the same
            triple always maps to the same lock so its mutations serialise.

        Returns
        -------
        StripeLock
            One of the fixed :data:`_MUTATION_STRIPES` process-wide locks.
        """
        name = f"{self._engine_name}:{entity_type}:{entity_id}"
        return self._mutation_locks[hash(name) % self._MUTATION_STRIPES]

    def _authoritative_load(self, entity_type: str, entity_id: str) -> dict[str, Any] | None:
        """Load an entity bypassing the session's identity-map cache.

        Inside a read-modify-write the prior :meth:`_store` commits via a Core
        upsert that does not refresh the ORM identity map, and the session keeps
        objects unexpired after commit. Expiring first forces the query to read
        the committed truth, so a reused session cannot mutate a stale copy and
        lose a concurrent writer's increment.
        """
        if self._db is not None:
            self._db.expire_all()
        return self._load(entity_type, entity_id)

    def _store_if_absent(
        self,
        entity_type: str,
        entity_id: str,
        data: dict[str, Any],
        user_id: str | None = None,
    ) -> dict[str, Any]:
        """Return the stored entity, inserting ``data`` only when none exists.

        Get-or-create that never clobbers a concurrently created row: the
        check-and-insert runs under the per-key lock, so a reader racing an
        ``add_xp`` cannot overwrite the incremented record with a default.

        Parameters
        ----------
        entity_type, entity_id:
            Identify the entity within this engine.
        data:
            Initial state used only when the entity is absent.
        user_id:
            Owner forwarded to :meth:`_store` on insert.

        Returns
        -------
        dict
            The pre-existing entity, or ``data`` when it was just inserted.

        Raises
        ------
        NestedStripeLockError
            If the calling thread already holds a stripe lock.
        """
        with self._key_lock(entity_type, entity_id):
            existing = self._authoritative_load(entity_type, entity_id)
            if existing is not None:
                return existing
            self._store(entity_type, entity_id, data, user_id=user_id)
            return data

    def _mutate(
        self,
        entity_type: str,
        entity_id: str,
        mutate: Callable[[dict[str, Any]], dict[str, Any] | None],
        *,
        user_id: str | None = None,
        create_default: Callable[[], dict[str, Any]] | None = None,
    ) -> dict[str, Any] | None:
        """Atomically read-modify-write one entity, serialised per key.

        A separate :meth:`_load` then :meth:`_store` is lost-update prone: two
        callers can both read the same state, mutate independently, and the
        second write silently discards the first. ``_mutate`` closes that
        window by loading, applying ``mutate`` and persisting the result while
        holding the per-key lock, so concurrent callers on the same
        ``(engine, entity_type, entity_id)`` are serialised and every increment
        survives.

        The ``mutate`` callback runs while the stripe lock is held, so it must
        not take another stripe: a nested ``_mutate``, ``_store_if_absent`` or
        ``_key_lock`` raises :class:`NestedStripeLockError` and nothing is
        written.

        Parameters
        ----------
        entity_type, entity_id:
            Identify the entity within this engine.
        mutate:
            Callback receiving the current entity (in-place mutation is fine).
            It returns the mapping to persist, or ``None`` to abort without
            writing — used to reject an operation based on live state, e.g. a
            full group session or a wrong host.
        user_id:
            Owner forwarded to :meth:`_store`; ``None`` preserves the stored
            owner via the upsert coalesce.
        create_default:
            Builds the initial entity when none exists. When omitted and the
            entity is absent, ``_mutate`` returns ``None`` without calling
            ``mutate`` (the not-found contract of the mutating lookups).

        Returns
        -------
        dict or None
            The persisted entity, or ``None`` when the entity was absent with
            no default, or ``mutate`` aborted.

        Raises
        ------
        NestedStripeLockError
            If the calling thread already holds a stripe lock, or ``mutate``
            takes one.
        """
        with self._key_lock(entity_type, entity_id):
            current = self._authoritative_load(entity_type, entity_id)
            if current is None:
                if create_default is None:
                    return None
                current = create_default()
            updated = mutate(current)
            if updated is None:
                return None
            self._store(entity_type, entity_id, updated, user_id=user_id)
            return updated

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
        entity_type, entity_id:
            Identify the entity within this engine.
        user_id:
            The account that must own the row for it to be returned.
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
        self._mem_owner.pop(key, None)
        return self._mem.pop(key, None) is not None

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
        if self._mem_owner.get(key) != user_id:
            return False
        self._mem_owner.pop(key, None)
        return self._mem.pop(key, None) is not None

    def _list_entities(
        self,
        entity_type: str,
        user_id: str | None = None,
        limit: int | None = 100,
    ) -> list[dict[str, Any]]:
        """List all entities of a given type, optionally filtered by user.

        Parameters
        ----------
        entity_type:
            Logical kind of the entity within this engine.
        user_id:
            When given, only entities owned by this account (matched on the
            ``GenericStore.user_id`` column) are returned.
        limit:
            Maximum number of entities to return. Pass ``None`` for an
            unbounded listing — required wherever a silent cap would be a
            correctness bug (e.g. a GDPR delete cascade or a statistic whose
            sample must cover every recorded row).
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
        prefix = f"{entity_type}:"
        count = 0
        for k in self._mem:
            if k.startswith(prefix):
                if user_id is not None and self._mem_owner.get(k) != user_id:
                    continue
                count += 1
        return count
