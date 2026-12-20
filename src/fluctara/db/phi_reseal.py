# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sealing of stored plaintext rows of stores that seal at rest
"""Seal the plaintext rows of every ``generic_store`` engine that seals at rest.

A class opts into AES-GCM sealing with ``_seal_at_rest = True``
(:class:`fluctara.db.persistent.PersistentEngineMixin`). Rows written before the
flag was set, or while no PHI key was configured, stay plaintext until they are
rewritten, because :func:`fluctara.db.field_seal.unseal` reads both forms. This
module finds those rows and seals them in place, so a store's policy holds for
every stored row and not only for new writes.

The policy is declared per class but the rows are keyed by engine name, and an
unsealed class cannot read a sealed row. Every class that shares an engine name
must therefore declare the same policy: :func:`engine_seal_policies` reports the
declarations and :func:`sealed_engine_names` refuses an engine whose classes
disagree.
"""

from __future__ import annotations

import functools
import importlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from sqlalchemy import func, inspect, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import Session

import fluctara
from fluctara.db import field_seal
from fluctara.db.models import (
    GenericStore,
    SelfTrackingEventRecord,
    SelfTrackingPeriodRecord,
    SelfTrackingStudyRecord,
)
from fluctara.db.persistent import PersistentEngineMixin

#: Rows read and sealed per transaction unless the caller chooses otherwise.
DEFAULT_BATCH_SIZE = 500


class ResealRefused(RuntimeError):
    """The pass was asked for something that would leave a store unreadable or unsealed."""


@dataclass(frozen=True)
class ResealReport:
    """The outcome of one pass over the sealing engines.

    Attributes
    ----------
    engines : tuple[str, ...]
        The engines the pass covered, sorted, each named once.
    plaintext_rows : int
        Rows found without the sealed-payload prefix.
    sealed_rows : int
        Rows this pass sealed. Lower than ``plaintext_rows`` on a dry run, and when
        the application rewrote a row between the read and the update (it is then
        already sealed by its own class).
    applied : bool
        Whether rows were sealed (``False`` for the default dry run).
    """

    engines: tuple[str, ...]
    plaintext_rows: int
    sealed_rows: int
    applied: bool

    def to_json(self) -> dict[str, object]:
        """Return the report as a value-free JSON object (counts and engine names only)."""
        return {
            "schema": "fluctara.phi-reseal-report.v1",
            "engines": list(self.engines),
            "plaintext_rows": self.plaintext_rows,
            "sealed_rows": self.sealed_rows,
            "applied": self.applied,
        }


@functools.cache
def _engine_modules() -> tuple[str, ...]:
    """Dotted names of the package modules whose source mentions the storage mixin."""
    root = Path(fluctara.__file__).parent
    names: list[str] = []
    for path in sorted(root.rglob("*.py")):
        if PersistentEngineMixin.__name__ not in path.read_text(encoding="utf-8"):
            continue
        parts = path.relative_to(root.parent).with_suffix("").parts
        names.append(".".join(parts[:-1] if parts[-1] == "__init__" else parts))
    return tuple(names)


def engine_seal_policies() -> dict[str, frozenset[bool]]:
    """Map every package engine name to the seal policies its classes declare.

    Every package module that mentions the mixin is imported first, so the map
    covers every class that can write the table, inherited flags included.

    Returns
    -------
    dict[str, frozenset[bool]]
        Engine name to the set of ``_seal_at_rest`` values of its classes; a set
        with both values is a mixed engine.
    """
    for name in _engine_modules():
        importlib.import_module(name)
    policies: dict[str, set[bool]] = {}
    pending = list(PersistentEngineMixin.__subclasses__())
    while pending:
        cls = pending.pop()
        pending.extend(cls.__subclasses__())
        if cls.__module__.startswith("fluctara.") and cls._engine_name != "unknown":
            policies.setdefault(cls._engine_name, set()).add(bool(cls._seal_at_rest))
    return {name: frozenset(values) for name, values in policies.items()}


def sealed_engines_from(policies: Mapping[str, frozenset[bool]]) -> tuple[str, ...]:
    """Return the engine names in ``policies`` whose every class seals at rest, sorted.

    Parameters
    ----------
    policies : Mapping[str, frozenset[bool]]
        Engine name to declared policies, as :func:`engine_seal_policies` returns.

    Returns
    -------
    tuple[str, ...]
        Sorted engines for which every storage class seals data at rest.

    Raises
    ------
    ResealRefused
        When an engine's classes declare different policies; sealing its rows
        could make the plaintext class's rows unreadable.
    """
    mixed = sorted(name for name, values in policies.items() if len(values) > 1)
    if mixed:
        raise ResealRefused(f"engines with mixed seal-at-rest policies: {', '.join(mixed)}")
    return tuple(sorted(name for name, values in policies.items() if values == {True}))


def sealed_engine_names() -> tuple[str, ...]:
    """Return the package's engine names whose every class seals at rest, sorted.

    Returns
    -------
    tuple[str, ...]
        Sorted names of engines with complete sealing coverage.

    Notes
    -----
    ``ResealRefused`` — When an engine's classes declare different policies (see
    :func:`sealed_engines_from`).
    """
    return sealed_engines_from(engine_seal_policies())


def reseal_plaintext_rows(
    db: Session,
    engines: Sequence[str],
    *,
    apply: bool = False,
    batch_size: int = DEFAULT_BATCH_SIZE,
) -> ResealReport:
    """Count the plaintext rows of ``engines`` and, with ``apply``, seal them.

    Rows are visited in id order, ``batch_size`` per transaction. Each is sealed by
    a compare-and-set update on the payload just read, so a row the application
    rewrites meanwhile is left as written, and ``updated_at`` keeps its value, since
    the content does not change. Rows stay readable throughout, because
    the mixin reads sealed and plaintext rows alike. The default is a dry run that
    only counts. A payload that is not JSON stops the pass before anything in its
    batch is committed.

    Parameters
    ----------
    db : Session
        A session on the application database.
    engines : Sequence[str]
        Engine names to cover; each must be one of :func:`sealed_engine_names`.
    apply : bool
        Seal the rows. Without it the database is not changed.
    batch_size : int
        Rows read and sealed per transaction, at least 1.

    Returns
    -------
    ResealReport
        Value-free counts.

    Raises
    ------
    ResealRefused
        When ``batch_size`` is below 1, an engine does not seal at rest, or
        ``apply`` is set without a configured PHI key.

    Notes
    -----
    ``json.JSONDecodeError`` — When a plaintext payload is not JSON (a corrupt row
    is never sealed).
    """
    if batch_size < 1:
        raise ResealRefused("batch_size must be at least 1")
    not_sealing = sorted(set(engines) - set(sealed_engine_names()))
    if not_sealing:
        raise ResealRefused(f"engines that do not seal at rest: {', '.join(not_sealing)}")
    if apply and not field_seal.phi_seal_enabled():
        raise ResealRefused("FLUCTARA_PHI_ENCRYPTION_KEY must be set to seal stored rows")
    plaintext_rows = sealed_rows = 0
    last_id = 0
    while True:
        rows = db.execute(
            select(GenericStore.id, GenericStore.data_json)
            .where(
                GenericStore.engine.in_(list(engines)),
                GenericStore.id > last_id,
                ~GenericStore.data_json.startswith(field_seal.SEALED_PAYLOAD_PREFIX),
            )
            .order_by(GenericStore.id)
            .limit(batch_size)
        ).all()
        if not rows:
            break
        plaintext_rows += len(rows)
        if apply:
            for row_id, payload in rows:
                json.loads(payload)
                result = cast(
                    CursorResult[Any],
                    db.execute(
                        update(GenericStore)
                        .where(GenericStore.id == row_id, GenericStore.data_json == payload)
                        .values(
                            data_json=field_seal.seal(payload),
                            updated_at=GenericStore.updated_at,
                        )
                    ),
                )
                sealed_rows += result.rowcount
            db.commit()
        last_id = rows[-1][0]
    return ResealReport(tuple(sorted(set(engines))), plaintext_rows, sealed_rows, apply)


@dataclass(frozen=True)
class ResealTargetReport:
    """Bounded reseal summary for one stored table/column target.

    Attributes
    ----------
    target : str
        Logical target identifier (for example ``generic_store.data_json``).
    plaintext_rows : int
        Total eligible plaintext rows present before this pass ran.
    sealed_rows : int
        Rows sealed during this pass (``0`` on a dry run).
    remaining_plaintext_rows : int
        Eligible plaintext rows still unsealed after this pass finishes.
    batches_executed : int
        Number of bounded transaction batches executed for this target.
    """

    target: str
    plaintext_rows: int
    sealed_rows: int
    remaining_plaintext_rows: int
    batches_executed: int

    def to_json(self) -> dict[str, object]:
        """Return a value-free JSON projection for this target."""
        return {
            "target": self.target,
            "plaintext_rows": self.plaintext_rows,
            "sealed_rows": self.sealed_rows,
            "remaining_plaintext_rows": self.remaining_plaintext_rows,
            "batches_executed": self.batches_executed,
        }


@dataclass(frozen=True)
class StorageRetirementReport:
    """Physical journal/page retirement outcome for pre-seal plaintext copies.

    Attributes
    ----------
    backend : str
        Database dialect name (for example ``sqlite``).
    wal_checkpoint_attempted : bool
        ``True`` when ``PRAGMA wal_checkpoint(TRUNCATE)`` was attempted.
    wal_checkpoint_truncated : bool
        ``True`` only when the checkpoint reported no contention and zero
        uncheckpointed WAL frames remaining (or WAL mode is inactive).
    wal_checkpoint_busy : bool
        ``True`` when SQLite ``PRAGMA wal_checkpoint(TRUNCATE)`` reported a
        non-zero ``busy`` flag due to concurrent connection contention (reader
        or writer). SQLite reports only whether the checkpoint was blocked,
        not the holder count or transaction type.
    vacuum_executed : bool
        ``True`` when an explicit offline ``VACUUM`` plus follow-up WAL
        truncation completed to rewrite historical freelist pages.
    vacuum_error : str | None
        Exception class/message when ``VACUUM`` failed separately from WAL
        checkpointing, or ``None`` when ``VACUUM`` was not requested or succeeded.
    remaining_wal_frames : int
        Remaining WAL frame count reported after the checkpoint attempt.
    note : str
        Operator-facing summary of what storage surfaces are retired and any
        remaining steps required under the custody policy.
    """

    backend: str
    wal_checkpoint_attempted: bool
    wal_checkpoint_truncated: bool
    wal_checkpoint_busy: bool
    vacuum_executed: bool
    vacuum_error: str | None
    remaining_wal_frames: int
    note: str

    def to_json(self) -> dict[str, object]:
        """Return a value-free JSON projection of physical storage retirement."""
        return {
            "backend": self.backend,
            "wal_checkpoint_attempted": self.wal_checkpoint_attempted,
            "wal_checkpoint_truncated": self.wal_checkpoint_truncated,
            "wal_checkpoint_busy": self.wal_checkpoint_busy,
            "vacuum_executed": self.vacuum_executed,
            "vacuum_error": self.vacuum_error,
            "remaining_wal_frames": self.remaining_wal_frames,
            "note": self.note,
        }


def retire_sqlite_plaintext_copies(
    bind: Any,
    *,
    vacuum: bool = False,
) -> StorageRetirementReport:
    """Attempt controlled WAL truncation (and optional ``VACUUM``) after resealing.

    Parameters
    ----------
    bind : Any
        SQLAlchemy ``Engine`` or ``Connection`` backing the migrated database.
    vacuum : bool
        When ``True`` and ``PRAGMA wal_checkpoint(TRUNCATE)`` reports no
        contention, executes an offline ``VACUUM`` followed by a second
        ``PRAGMA wal_checkpoint(TRUNCATE)`` so both ``-wal`` frames and
        main-database freelist pages are rewritten.

    Returns
    -------
    StorageRetirementReport
        Measured physical retirement status reporting WAL checkpoint contention
        and ``VACUUM`` failures separately without guessing lock holder types.
    """
    dialect = getattr(getattr(bind, "dialect", None), "name", "unknown")
    if dialect != "sqlite":
        return StorageRetirementReport(
            backend=str(dialect),
            wal_checkpoint_attempted=False,
            wal_checkpoint_truncated=False,
            wal_checkpoint_busy=False,
            vacuum_executed=False,
            vacuum_error=None,
            remaining_wal_frames=0,
            note=(
                "Live SQL rows are qualified; physical journal and historical page "
                "retirement on non-SQLite backends follows database-engine vacuum "
                "and backup-rotation custody procedures."
            ),
        )
    engine = getattr(bind, "engine", bind)
    raw = engine.raw_connection()
    wal_attempted = False
    wal_busy = False
    log_frames = 0
    truncated = False
    vacuum_done = False
    vacuum_error: str | None = None
    try:
        dbapi_conn = getattr(raw, "driver_connection", raw)
        prev_isolation = getattr(dbapi_conn, "isolation_level", None)
        if hasattr(dbapi_conn, "isolation_level"):
            dbapi_conn.isolation_level = None
        try:
            cur = dbapi_conn.cursor()
            mode_row = cur.execute("PRAGMA journal_mode").fetchone()
            journal_mode = str(mode_row[0]).lower() if mode_row else ""
            if journal_mode == "wal":
                wal_attempted = True
                row = cur.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                wal_busy = bool(int(row[0])) if row else True
                raw_log = int(row[1]) if row else 0
                log_frames = max(0, raw_log)
                truncated = (not wal_busy) and raw_log <= 0
            else:
                wal_attempted = False
                wal_busy = False
                log_frames = 0
                truncated = True
            if vacuum and truncated:
                try:
                    cur.execute("VACUUM")
                except Exception as exc:
                    vacuum_error = f"{type(exc).__name__}: {exc}"[:256]
                    vacuum_done = False
                else:
                    if journal_mode == "wal":
                        row2 = cur.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
                        wal_busy = bool(int(row2[0])) if row2 else True
                        raw_log2 = int(row2[1]) if row2 else 0
                        log_frames = max(0, raw_log2)
                        truncated = (not wal_busy) and raw_log2 <= 0
                    vacuum_done = truncated
            cur.close()
        finally:
            if hasattr(dbapi_conn, "isolation_level"):
                dbapi_conn.isolation_level = prev_isolation
    finally:
        raw.close()

    if vacuum_done:
        note = (
            "SQLite WAL truncated (or inactive) and VACUUM rewrote database pages; "
            "pre-migration backups follow separate operator retention rotation."
        )
    elif vacuum_error is not None:
        note = (
            f"SQLite WAL truncated, but VACUUM failed ({vacuum_error}). "
            "Resolve the database lock or storage condition and re-run with "
            "--apply --vacuum to rewrite historical freelist pages."
        )
    elif wal_busy or not truncated:
        note = (
            "Live SQL rows are sealed, but concurrent SQLite connection contention "
            "(reader or writer) prevented WAL truncation. Quiesce active connections "
            "and re-run with --apply --vacuum to retire pre-seal plaintext from the "
            "WAL and freelist."
        )
    else:
        note = (
            "SQLite WAL truncated to zero frames (or inactive). Run with --vacuum "
            "during a quiet maintenance window to also rewrite historical freelist "
            "pages in the main database file; pre-migration backups follow separate "
            "retention rotation."
        )
    return StorageRetirementReport(
        backend="sqlite",
        wal_checkpoint_attempted=wal_attempted,
        wal_checkpoint_truncated=truncated,
        wal_checkpoint_busy=wal_busy,
        vacuum_executed=vacuum_done,
        vacuum_error=vacuum_error,
        remaining_wal_frames=log_frames,
        note=note,
    )


@dataclass(frozen=True)
class FullPhiResealReport:
    """Outcome of a bounded, restartable PHI at-rest reseal pass across all tables.

    ``completed`` qualifies **live SQL row values** across ``generic_store`` and
    self-tracking tables. Physical retirement of pre-seal WAL frames and freelist
    pages is reported separately in :attr:`storage_retirement`.

    Attributes
    ----------
    engines : tuple[str, ...]
        Sorted sealing ``generic_store`` engine names covered by the pass.
    plaintext_rows : int
        Total eligible plaintext rows present across all targets before the pass.
    sealed_rows : int
        Total rows sealed in this pass (``0`` on a dry run).
    remaining_plaintext_rows : int
        Eligible plaintext rows still remaining after this pass (``0`` when done).
    batches_executed : int
        Number of bounded batches processed during this pass.
    completed : bool
        ``True`` when ``remaining_plaintext_rows == 0`` for live SQL rows.
    applied : bool
        ``True`` when sealing writes were enabled, ``False`` on a dry run.
    targets : tuple[ResealTargetReport, ...]
        Per-target value-free breakdown covering ``generic_store`` and
        self-tracking experiment tables.
    storage_retirement : StorageRetirementReport | None
        Physical journal/page retirement report separating live-row completion
        from historical SQLite WAL/freelist cleanup.
    """

    engines: tuple[str, ...]
    plaintext_rows: int
    sealed_rows: int
    remaining_plaintext_rows: int
    batches_executed: int
    completed: bool
    applied: bool
    targets: tuple[ResealTargetReport, ...]
    storage_retirement: StorageRetirementReport | None = None

    def to_json(self) -> dict[str, object]:
        """Return a value-free JSON report suitable for operator audit evidence."""
        return {
            "schema": "fluctara.phi-reseal-report.v2",
            "completion_scope": "live_sql_rows",
            "engines": list(self.engines),
            "plaintext_rows": self.plaintext_rows,
            "sealed_rows": self.sealed_rows,
            "remaining_plaintext_rows": self.remaining_plaintext_rows,
            "batches_executed": self.batches_executed,
            "completed": self.completed,
            "logical_rows_completed": self.completed,
            "applied": self.applied,
            "targets": [target.to_json() for target in self.targets],
            "storage_retirement": (
                self.storage_retirement.to_json() if self.storage_retirement is not None else None
            ),
        }


def _reseal_column_target(
    db: Session,
    *,
    target_name: str,
    table_name: str,
    pk_col: Any,
    value_col: Any,
    extra_predicates: tuple[Any, ...],
    preserve_updated_at: Any | None,
    apply: bool,
    batch_size: int,
    remaining_batch_budget: int | None,
) -> tuple[ResealTargetReport, int | None]:
    """Count and optionally reseal one JSON column in bounded compare-and-set batches."""
    bind = db.get_bind()
    if bind is None or not inspect(bind).has_table(table_name):
        return (
            ResealTargetReport(target_name, 0, 0, 0, 0),
            remaining_batch_budget,
        )
    base_where = (
        *extra_predicates,
        value_col.is_not(None),
        value_col != "",
        ~value_col.startswith(field_seal.SEALED_PAYLOAD_PREFIX),
    )
    total_before = int(db.execute(select(func.count()).where(*base_where)).scalar_one() or 0)
    if not apply or total_before == 0:
        return (
            ResealTargetReport(target_name, total_before, 0, total_before, 0),
            remaining_batch_budget,
        )
    sealed_rows = 0
    batches_executed = 0
    last_pk = 0
    while True:
        if remaining_batch_budget is not None and remaining_batch_budget <= 0:
            break
        rows = db.execute(
            select(pk_col, value_col)
            .where(*base_where, pk_col > last_pk)
            .order_by(pk_col)
            .limit(batch_size)
        ).all()
        if not rows:
            break
        batches_executed += 1
        if remaining_batch_budget is not None:
            remaining_batch_budget -= 1
        for row_pk, payload in rows:
            json.loads(payload)
            values: dict[str, Any] = {value_col.key: field_seal.seal(payload)}
            if preserve_updated_at is not None:
                values[preserve_updated_at.key] = preserve_updated_at
            result = cast(
                CursorResult[Any],
                db.execute(
                    update(pk_col.class_)
                    .where(pk_col == row_pk, value_col == payload)
                    .values(**values)
                ),
            )
            sealed_rows += int(result.rowcount or 0)
        db.commit()
        last_pk = int(rows[-1][0])
    remaining_after = int(db.execute(select(func.count()).where(*base_where)).scalar_one() or 0)
    return (
        ResealTargetReport(
            target=target_name,
            plaintext_rows=total_before,
            sealed_rows=sealed_rows,
            remaining_plaintext_rows=remaining_after,
            batches_executed=batches_executed,
        ),
        remaining_batch_budget,
    )


def reseal_all_plaintext_phi(
    db: Session,
    *,
    engines: Sequence[str] | None = None,
    apply: bool = False,
    batch_size: int = DEFAULT_BATCH_SIZE,
    max_batches: int | None = None,
    retire_storage: bool = True,
    vacuum: bool = False,
) -> FullPhiResealReport:
    """Count and seal historical plaintext PHI across ``generic_store`` and experiment tables.

    Runs in bounded, restartable compare-and-set transactions. Callers may cap
    per-invocation work via ``max_batches`` and repeat until ``completed`` is
    ``True`` (``remaining_plaintext_rows == 0``).

    Parameters
    ----------
    db : Session
        SQLAlchemy session bound to the application database.
    engines : Sequence[str] | None
        Optional subset of :func:`sealed_engine_names`; defaults to all sealing
        engines in the package.
    apply : bool
        Seal eligible rows when ``True``; dry-run count only when ``False``.
    batch_size : int
        Rows processed per committed transaction (minimum 1).
    max_batches : int | None
        Optional maximum number of batches across all targets for one run
        (minimum 1 when set).
    retire_storage : bool
        Whether to retire the old storage after resealing.
    vacuum : bool
        Whether to compact the database after resealing.

    Returns
    -------
    FullPhiResealReport
        Value-free migration evidence with per-target counts and completion flag.

    Raises
    ------
    ResealRefused
        When ``batch_size`` or ``max_batches`` is invalid, an engine does not
        seal at rest, or ``apply=True`` without ``FLUCTARA_PHI_ENCRYPTION_KEY``.

    Notes
    -----
    ``json.JSONDecodeError`` — When an eligible plaintext payload is not valid JSON.
    """
    if batch_size < 1:
        raise ResealRefused("batch_size must be at least 1")
    if max_batches is not None and max_batches < 1:
        raise ResealRefused("max_batches must be at least 1")
    all_sealed = sealed_engine_names()
    selected = tuple(sorted(set(all_sealed if engines is None else engines)))
    not_sealing = sorted(set(selected) - set(all_sealed))
    if not_sealing:
        raise ResealRefused(f"engines that do not seal at rest: {', '.join(not_sealing)}")
    if apply and not field_seal.phi_seal_enabled():
        raise ResealRefused("FLUCTARA_PHI_ENCRYPTION_KEY must be set to seal stored rows")

    budget = max_batches
    targets: list[ResealTargetReport] = []

    generic_report, budget = _reseal_column_target(
        db,
        target_name="generic_store.data_json",
        table_name="generic_store",
        pk_col=GenericStore.id,
        value_col=GenericStore.data_json,
        extra_predicates=(GenericStore.engine.in_(list(selected)),)
        if selected
        else (GenericStore.id < 0,),
        preserve_updated_at=GenericStore.updated_at,
        apply=apply,
        batch_size=batch_size,
        remaining_batch_budget=budget,
    )
    targets.append(generic_report)

    period_report, budget = _reseal_column_target(
        db,
        target_name="self_tracking_periods.observation_json",
        table_name="self_tracking_periods",
        pk_col=SelfTrackingPeriodRecord.row_id,
        value_col=SelfTrackingPeriodRecord.observation_json,
        extra_predicates=(),
        preserve_updated_at=None,
        apply=apply,
        batch_size=batch_size,
        remaining_batch_budget=budget,
    )
    targets.append(period_report)

    event_report, budget = _reseal_column_target(
        db,
        target_name="self_tracking_events.event_json",
        table_name="self_tracking_events",
        pk_col=SelfTrackingEventRecord.row_id,
        value_col=SelfTrackingEventRecord.event_json,
        extra_predicates=(),
        preserve_updated_at=None,
        apply=apply,
        batch_size=batch_size,
        remaining_batch_budget=budget,
    )
    targets.append(event_report)

    for target_name, table_name, pk_col, value_col in (
        (
            "self_tracking_studies.allocation_json",
            "self_tracking_studies",
            SelfTrackingStudyRecord.row_id,
            SelfTrackingStudyRecord.allocation_json,
        ),
        (
            "self_tracking_periods.playback_json",
            "self_tracking_periods",
            SelfTrackingPeriodRecord.row_id,
            SelfTrackingPeriodRecord.playback_json,
        ),
    ):
        blinded_report, budget = _reseal_column_target(
            db,
            target_name=target_name,
            table_name=table_name,
            pk_col=pk_col,
            value_col=value_col,
            extra_predicates=(),
            preserve_updated_at=None,
            apply=apply,
            batch_size=batch_size,
            remaining_batch_budget=budget,
        )
        targets.append(blinded_report)

    total_plain = sum(item.plaintext_rows for item in targets)
    total_sealed = sum(item.sealed_rows for item in targets)
    total_remaining = sum(item.remaining_plaintext_rows for item in targets)
    total_batches = sum(item.batches_executed for item in targets)
    completed = total_remaining == 0
    bind = db.get_bind()
    dialect = getattr(getattr(bind, "dialect", None), "name", "unknown")
    if apply and completed and retire_storage and bind is not None:
        db.commit()
        storage_retirement = retire_sqlite_plaintext_copies(bind, vacuum=vacuum)
    else:
        storage_retirement = StorageRetirementReport(
            backend=str(dialect),
            wal_checkpoint_attempted=False,
            wal_checkpoint_truncated=False,
            vacuum_executed=False,
            wal_checkpoint_busy=False,
            vacuum_error=None,
            remaining_wal_frames=0,
            note=(
                "Physical journal/page retirement runs only after all live SQL "
                "plaintext rows reach zero under --apply."
            ),
        )
    return FullPhiResealReport(
        engines=selected,
        plaintext_rows=total_plain,
        sealed_rows=total_sealed,
        remaining_plaintext_rows=total_remaining,
        batches_executed=total_batches,
        completed=completed,
        applied=apply,
        targets=tuple(targets),
        storage_retirement=storage_retirement,
    )


__all__ = [
    "DEFAULT_BATCH_SIZE",
    "FullPhiResealReport",
    "ResealRefused",
    "ResealReport",
    "ResealTargetReport",
    "StorageRetirementReport",
    "engine_seal_policies",
    "reseal_all_plaintext_phi",
    "reseal_plaintext_rows",
    "retire_sqlite_plaintext_copies",
    "sealed_engine_names",
    "sealed_engines_from",
]
