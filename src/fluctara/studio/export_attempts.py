# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Durable Studio child launch custody
"""Prevent redispatch after controller or child death before ledger dispatch."""

import sqlite3
from contextlib import closing

from fluctara.billing.resource_ledger import ResourceConflict
from fluctara.billing.resource_workers import verify_inherited_resource_guard


def record_studio_export_attempt(path: str, owner: str, operation_id: str, descriptor: int) -> bool:
    """Record one launch under the actual exclusive export lease before spawning.

    Parameters
    ----------
    path : str
        Existing billing authority initialized by StudioExportStore.
    owner, operation_id : str
        Exact original reservation. No owner or input data enters this table.
    descriptor : int
        Held exclusive export guard inherited by the subsequent child.

    Returns
    -------
    bool
        False if cancellation or settlement already made dispatch unavailable.

    Raises
    ------
    ResourceConflict
        Another durable attempt already exists. It must be recovered, never retried.
    ResourceWorkersBusy, OSError
        The descriptor cannot prove exclusive custody of the current named guard.
    """
    identity = verify_inherited_resource_guard(path + ".studio-export", descriptor, exclusive=True)
    with closing(sqlite3.connect(path, timeout=15)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT o.status,j.cancellation_requested FROM resource_operations o "
            "JOIN studio_export_jobs j USING(operation_id) "
            "WHERE o.owner=? AND o.operation_id=? AND o.resource='exports'",
            (owner, operation_id),
        ).fetchone()
        if row is None or row != ("reserved", 0):
            return False
        if db.execute(
            "SELECT 1 FROM studio_export_attempts WHERE operation_id=?", (operation_id,)
        ).fetchone():
            raise ResourceConflict("Studio export launch already owns durable custody")
        db.execute("INSERT INTO studio_export_attempts VALUES (?,?)", (operation_id, identity))
    return True


def studio_export_attempt_identity(path: str, owner: str, operation_id: str) -> str | None:
    """Read only an owned Studio launch's persisted named-guard identity.

    Parameters
    ----------
    path : str
        Existing billing database initialized by the job store.
    owner, operation_id : str
        Exact owner-scoped reservation, excluding other export products.

    Returns
    -------
    str or None
        Original device/inode identity, or None when no owned launch exists.
    """
    with closing(sqlite3.connect(path, timeout=15)) as db:
        row = db.execute(
            "SELECT a.lock_identity FROM studio_export_attempts a "
            "JOIN resource_operations o USING(operation_id) "
            "WHERE o.owner=? AND o.operation_id=? AND o.resource='exports'",
            (owner, operation_id),
        ).fetchone()
    return None if row is None else str(row[0])


def unstarted_studio_export_attempts(path: str) -> list[tuple[str, str]]:
    """Observe launched reservations for recovery before new FIFO work.

    Parameters
    ----------
    path : str
        Existing shared billing and Studio orchestration database.

    Returns
    -------
    list of tuple[str, str]
        At most 100 original owner/operation pairs ordered by admission sequence.
        Started and terminal operations do not require pre-dispatch reconciliation.
    """
    with closing(sqlite3.connect(path, timeout=15)) as db:
        rows = db.execute(
            "SELECT o.owner,o.operation_id FROM studio_export_attempts a "
            "JOIN resource_operations o USING(operation_id) "
            "JOIN studio_export_jobs j USING(operation_id) "
            "WHERE o.status='reserved' AND o.resource='exports' ORDER BY j.sequence LIMIT 100"
        ).fetchall()
    return [(str(owner), str(operation)) for owner, operation in rows]
