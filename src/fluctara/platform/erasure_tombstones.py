# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Erased-account Tombstones
"""Erased-account tombstones in the auth database.

Access tokens carry the account's security epoch, and a missing account row reads as
epoch 0 — the epoch every new account starts with — because many callers and tests
mint tokens for ids that never had a row. An erased account therefore kept its last
access token (15 minutes) and any other epoch-bound credential working after
erasure. Erasure now leaves a tombstone holding only the opaque account id, the
erasure time and the epoch the account had when it was erased;
:meth:`fluctara.platform.store.UserStore.session_epoch` reads it and answers
:data:`ERASED_EPOCH`, which no token carries.

The recorded epoch serves one purpose: a token that was current at erasure may still
resume or replay that erasure (``DELETE /api/v1/privacy/data`` with its idempotency
key), because the auth store is erased before later components, and a job left
partial by a failing component is finished by exactly that retry. Every other route
and socket refuses it. Tombstones are pruned once they outlive every session
credential.
"""

from __future__ import annotations

import sqlite3
import time

from fluctara.platform.auth import REFRESH_TTL_S

#: Epoch reported for an erased account; tokens carry non-negative epochs, so none match.
ERASED_EPOCH = -1

#: How long a tombstone is kept: the lifetime of the longest-lived session credential.
ERASURE_TOMBSTONE_RETENTION_S = REFRESH_TTL_S

_CREATE_ERASED_ACCOUNTS = """
CREATE TABLE IF NOT EXISTS erased_accounts (
    user_id TEXT PRIMARY KEY,
    erased_at REAL NOT NULL,
    prior_epoch INTEGER NOT NULL
)
"""


def ensure_tombstone_schema(conn: sqlite3.Connection) -> None:
    """Create the tombstone table if it is absent; the caller commits."""
    conn.execute(_CREATE_ERASED_ACCOUNTS)


def record_erasure(
    conn: sqlite3.Connection,
    user_id: str,
    prior_epoch: int,
    now: float | None = None,
) -> None:
    """Tombstone ``user_id`` and prune tombstones past retention; the caller commits.

    The first tombstone for an id stands: a later erasure pass (the row is already
    gone) neither moves its time nor replaces the epoch it recorded.

    Parameters
    ----------
    conn : sqlite3.Connection
        Connection to the auth database, inside the erasure's transaction.
    user_id : str
        Opaque id of the erased account.
    prior_epoch : int
        The account's security epoch just before its row was deleted (0 when it had
        no row).
    now : float | None
        Erasure time in Unix seconds; the current time when omitted.

    Raises
    ------
    ValueError
        The prior account epoch is negative.
    """
    if prior_epoch < 0:
        raise ValueError("an erased account's prior epoch must be non-negative")
    erased_at = time.time() if now is None else now
    ensure_tombstone_schema(conn)
    conn.execute(
        "INSERT INTO erased_accounts (user_id, erased_at, prior_epoch) VALUES (?, ?, ?) "
        "ON CONFLICT(user_id) DO NOTHING",
        (user_id, erased_at, prior_epoch),
    )
    conn.execute(
        "DELETE FROM erased_accounts WHERE erased_at < ?",
        (erased_at - ERASURE_TOMBSTONE_RETENTION_S,),
    )


def erasure_epoch(conn: sqlite3.Connection, user_id: str) -> int | None:
    """Return the epoch ``user_id`` had when erased, or ``None`` without a tombstone."""
    row = conn.execute(
        "SELECT prior_epoch FROM erased_accounts WHERE user_id = ?", (user_id,)
    ).fetchone()
    return None if row is None else int(row[0])


def account_epoch(conn: sqlite3.Connection, user_id: str) -> int:
    """Return the epoch of ``user_id``'s account row, or 0 when it has none.

    Read inside the erasure's transaction, just before the row is deleted. A users
    table from before account epochs (no ``security_epoch`` column) reads as 0, the
    epoch every token of such a database carries.
    """
    columns = {str(column[1]) for column in conn.execute("PRAGMA table_info(users)")}
    if "security_epoch" not in columns:
        return 0
    row = conn.execute("SELECT security_epoch FROM users WHERE id = ?", (user_id,)).fetchone()
    return 0 if row is None else int(row[0])
