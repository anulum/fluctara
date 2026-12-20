# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Parallel Studio export slot leases and crash re-lease custody
"""Track per-slot kernel leases and bounded crash re-leasing for parallel exports."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from fluctara.billing.resource_ledger import (
    ResourceConflict,
    ResourceOperation,
    TransactionCustody,
)
from fluctara.billing.resource_schema import initialise_resource_schema
from fluctara.studio.export_runtime import MAX_CONCURRENT_EXPORTS

#: Reference PostgreSQL ``FOR UPDATE SKIP LOCKED`` query template for a future
#: PostgreSQL-backed controller. The currently deployed Studio export controller
#: executes against the file-backed SQLite ledger using ``BEGIN IMMEDIATE``
#: transactions fenced by per-slot exclusive kernel guard files.
POSTGRESQL_SKIP_LOCKED_CLAIM_SQL = (
    "SELECT o.owner, o.operation_id "
    "FROM studio_export_jobs j "
    "JOIN resource_operations o USING (operation_id) "
    "WHERE o.resource = 'exports' AND o.status = 'reserved' "
    "AND NOT EXISTS ("
    "SELECT 1 FROM studio_export_attempts a WHERE a.operation_id = o.operation_id"
    ") "
    "ORDER BY j.sequence ASC "
    "FOR UPDATE OF j SKIP LOCKED "
    "LIMIT 1"
)


@dataclass(frozen=True, slots=True)
class StudioExportLease:
    """Persisted per-slot lease and crash-retry metadata for one Studio export.

    Attributes
    ----------
    operation_id : str
        Unique ledger operation identifier.
    slot_index : int
        Zero-based worker slot holding or last owning this operation.
    slot_lock_identity : str
        ``dev:ino`` identity of the exclusive kernel guard file for ``slot_index``.
    lease_count : int
        Number of dispatch leases granted so far (starts at ``1``).
    clean_exit : bool
        ``True`` when the child exited deterministically (validation/render/budget error)
        rather than dying abnormally (e.g. ``SIGKILL``).
    """

    operation_id: str
    slot_index: int
    slot_lock_identity: str
    lease_count: int
    clean_exit: bool


def studio_export_slot_path(billing_path: str, slot_index: int = 0) -> str:
    """Return the named kernel-guard base path for ``slot_index``.

    Slot ``0`` retains the original ``<billing_path>.studio-export`` path for full
    backwards compatibility; parallel slots ``1..MAX_CONCURRENT_EXPORTS-1`` receive
    independent lock files ``<billing_path>.studio-export.slot-<k>``.

    Parameters
    ----------
    billing_path : str
        Shared file-backed billing SQLite database path.
    slot_index : int
        Zero-based slot index in ``0 .. MAX_CONCURRENT_EXPORTS - 1``.

    Returns
    -------
    str
        Guard path passed to
        :func:`~fluctara.billing.resource_workers.inheritable_resource_worker_guard`.

    Raises
    ------
    ValueError
        The requested slot index is outside the allowed range.
    """
    if type(slot_index) is not int or not 0 <= slot_index < MAX_CONCURRENT_EXPORTS:
        raise ValueError(
            f"Studio export slot index must be an integer in 0..{MAX_CONCURRENT_EXPORTS - 1}"
        )
    if slot_index == 0:
        return billing_path + ".studio-export"
    return f"{billing_path}.studio-export.slot-{slot_index}"


def studio_export_workspace(export_root: str, operation_id: str, lease_count: int) -> Path:
    """Return the private per-attempt workspace directory without overwriting prior partials.

    Attempt 1 uses ``<export_root>/<operation_id>``. Any crash re-lease uses
    ``<export_root>/<operation_id>.attempt-<lease_count>`` so partials from an
    abandoned worker remain preserved in original custody.
    """
    root = Path(export_root)
    if lease_count <= 1:
        return root / operation_id
    return root / f"{operation_id}.attempt-{lease_count}"


def _has_lease_table(db: sqlite3.Connection) -> bool:
    """Return whether the additive ``studio_export_leases`` table exists yet."""
    return (
        db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='studio_export_leases'"
        ).fetchone()
        is not None
    )


def ensure_studio_export_lease_schema(db: sqlite3.Connection) -> None:
    """Initialise the versioned ``studio-export-leases`` table inside an active write txn."""
    initialise_resource_schema(db, "studio-export-leases")


def record_studio_export_lease_in_txn(
    db: sqlite3.Connection,
    operation_id: str,
    slot_index: int,
    slot_lock_identity: str,
) -> int:
    """Record or update slot lease metadata inside an active ``BEGIN IMMEDIATE`` txn.

    Parameters
    ----------
    db : sqlite3.Connection
        Connection holding an active write transaction.
    operation_id : str
        Admitted Studio export operation identifier.
    slot_index : int
        Slot acquiring dispatch custody.
    slot_lock_identity : str
        Kernel ``dev:ino`` identity of ``slot_index``'s exclusive lock file.

    Returns
    -------
    int
        Current lease count for ``operation_id`` (``1`` on initial launch, ``>= 2``
        when re-leased after a prior abnormal crash).
    """
    ensure_studio_export_lease_schema(db)
    existing = db.execute(
        "SELECT lease_count FROM studio_export_leases WHERE operation_id=?",
        (operation_id,),
    ).fetchone()
    if existing is None:
        db.execute(
            "INSERT INTO studio_export_leases "
            "(operation_id,slot_index,slot_lock_identity,lease_count,clean_exit) "
            "VALUES (?,?,?,1,0)",
            (operation_id, slot_index, slot_lock_identity),
        )
        return 1
    db.execute(
        "UPDATE studio_export_leases "
        "SET slot_index=?,slot_lock_identity=?,clean_exit=0 "
        "WHERE operation_id=?",
        (slot_index, slot_lock_identity, operation_id),
    )
    return int(existing[0])


def read_studio_export_lease(path: str, operation_id: str) -> StudioExportLease | None:
    """Read persisted slot lease metadata for ``operation_id``, or ``None`` if absent."""
    with closing(sqlite3.connect(path, timeout=15)) as db:
        if not _has_lease_table(db):
            return None
        row = db.execute(
            "SELECT operation_id,slot_index,slot_lock_identity,lease_count,clean_exit "
            "FROM studio_export_leases WHERE operation_id=?",
            (operation_id,),
        ).fetchone()
    if row is None:
        return None
    return StudioExportLease(
        operation_id=str(row[0]),
        slot_index=int(row[1]),
        slot_lock_identity=str(row[2]),
        lease_count=int(row[3]),
        clean_exit=bool(row[4]),
    )


def mark_studio_export_clean_exit(path: str, operation_id: str) -> None:
    """Record that ``operation_id`` exited deterministically rather than crashing abnormally."""
    with closing(sqlite3.connect(path, timeout=15)) as db, db:
        if not _has_lease_table(db):
            return
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "UPDATE studio_export_leases SET clean_exit=1 WHERE operation_id=?",
            (operation_id,),
        )


def unstarted_attempts_for_slot(path: str, slot_index: int) -> list[tuple[str, str]]:
    """List pre-dispatch launch attempts bound to ``slot_index`` (plus legacy rows on slot 0)."""
    with closing(sqlite3.connect(path, timeout=15)) as db:
        if not _has_lease_table(db):
            if slot_index != 0:
                return []
            rows = db.execute(
                "SELECT o.owner,o.operation_id FROM studio_export_attempts a "
                "JOIN resource_operations o USING(operation_id) "
                "JOIN studio_export_jobs j USING(operation_id) "
                "WHERE o.status='reserved' AND o.resource='exports' "
                "ORDER BY j.sequence LIMIT 100"
            ).fetchall()
            return [(str(owner), str(operation)) for owner, operation in rows]
        if slot_index == 0:
            rows = db.execute(
                "SELECT o.owner,o.operation_id FROM studio_export_attempts a "
                "JOIN resource_operations o USING(operation_id) "
                "JOIN studio_export_jobs j USING(operation_id) "
                "LEFT JOIN studio_export_leases l USING(operation_id) "
                "WHERE o.status='reserved' AND o.resource='exports' "
                "AND (l.slot_index IS NULL OR l.slot_index=0) "
                "ORDER BY j.sequence LIMIT 100"
            ).fetchall()
        else:
            rows = db.execute(
                "SELECT o.owner,o.operation_id FROM studio_export_attempts a "
                "JOIN resource_operations o USING(operation_id) "
                "JOIN studio_export_jobs j USING(operation_id) "
                "JOIN studio_export_leases l USING(operation_id) "
                "WHERE o.status='reserved' AND o.resource='exports' "
                "AND l.slot_index=? "
                "ORDER BY j.sequence LIMIT 100",
                (slot_index,),
            ).fetchall()
    return [(str(owner), str(operation)) for owner, operation in rows]


def started_operations_for_slot(path: str, slot_index: int) -> list[tuple[str, str]]:
    """List started operations bound to ``slot_index`` (plus unleased legacy rows on slot 0)."""
    with closing(sqlite3.connect(path, timeout=15)) as db:
        if not _has_lease_table(db):
            if slot_index != 0:
                return []
            rows = db.execute(
                "SELECT o.owner,o.operation_id FROM studio_export_jobs j "
                "JOIN resource_operations o USING(operation_id) "
                "WHERE o.resource='exports' AND o.status='started' "
                "ORDER BY j.sequence LIMIT 100"
            ).fetchall()
            return [(str(owner), str(operation)) for owner, operation in rows]
        if slot_index == 0:
            rows = db.execute(
                "SELECT o.owner,o.operation_id FROM studio_export_jobs j "
                "JOIN resource_operations o USING(operation_id) "
                "LEFT JOIN studio_export_leases l USING(operation_id) "
                "WHERE o.resource='exports' AND o.status='started' "
                "AND (l.slot_index IS NULL OR l.slot_index=0) "
                "ORDER BY j.sequence LIMIT 100"
            ).fetchall()
        else:
            rows = db.execute(
                "SELECT o.owner,o.operation_id FROM studio_export_jobs j "
                "JOIN resource_operations o USING(operation_id) "
                "JOIN studio_export_leases l USING(operation_id) "
                "WHERE o.resource='exports' AND o.status='started' "
                "AND l.slot_index=? "
                "ORDER BY j.sequence LIMIT 100",
                (slot_index,),
            ).fetchall()
    return [(str(owner), str(operation)) for owner, operation in rows]


def orphaned_lease_slots(billing_path: str, max_concurrent_exports: int) -> list[int]:
    """Return sorted persisted slot indices ``>= max_concurrent_exports`` with active custody.

    When a host restarts with fewer configured export slots (for example,
    downsizing from two workers to one), crashed or unstarted work recorded on
    higher slots must still be recovered under its original slot guard before
    limiting new dispatch to ``0..max_concurrent_exports-1``.

    Parameters
    ----------
    billing_path : str
        Shared file-backed billing SQLite database path.
    max_concurrent_exports : int
        Current configured parallel export slot count.

    Returns
    -------
    list[int]
        Distinct slot indices ``>= max_concurrent_exports`` that own at least
        one unstarted attempt or ``started`` export operation.
    """
    with closing(sqlite3.connect(billing_path, timeout=15)) as db:
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='studio_export_leases'"
        ).fetchone():
            return []
        rows = db.execute(
            "SELECT DISTINCT l.slot_index FROM studio_export_leases l "
            "JOIN resource_operations o USING(operation_id) "
            "LEFT JOIN studio_export_attempts a USING(operation_id) "
            "WHERE o.resource='exports' "
            "AND l.slot_index >= ? "
            "AND (o.status='started' OR (o.status='reserved' AND a.operation_id IS NOT NULL)) "
            "ORDER BY l.slot_index ASC",
            (max_concurrent_exports,),
        ).fetchall()
    return [int(row[0]) for row in rows]


def re_lease_custody(operation_id: str, *, max_crash_re_leases: int) -> TransactionCustody:
    """Build atomic ledger custody that increments ``lease_count`` and clears the dead attempt."""

    def transition(db: sqlite3.Connection, operation: ResourceOperation) -> None:
        """Verify retry eligibility, advance lease count, and release the attempt row."""
        if operation.resource != "exports" or operation.operation_id != operation_id:
            raise ResourceConflict("Re-lease custody does not match this Studio export")
        cancel_row = db.execute(
            "SELECT cancellation_requested FROM studio_export_jobs WHERE operation_id=?",
            (operation_id,),
        ).fetchone()
        if cancel_row is None or int(cancel_row[0]) != 0:
            raise ResourceConflict("Cancelled Studio export cannot be re-leased")
        lease_row = db.execute(
            "SELECT lease_count,clean_exit FROM studio_export_leases WHERE operation_id=?",
            (operation_id,),
        ).fetchone()
        if lease_row is None or int(lease_row[1]) != 0 or int(lease_row[0]) > max_crash_re_leases:
            raise ResourceConflict("Studio export has exhausted its crash re-lease bound")
        db.execute(
            "UPDATE studio_export_leases SET lease_count=lease_count+1,clean_exit=0 "
            "WHERE operation_id=?",
            (operation_id,),
        )
        db.execute(
            "DELETE FROM studio_export_attempts WHERE operation_id=?",
            (operation_id,),
        )
        db.execute(
            "UPDATE studio_export_jobs SET receipt=NULL WHERE operation_id=?",
            (operation_id,),
        )

    return transition
