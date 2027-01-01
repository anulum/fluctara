# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — PostgreSQL schema writer coordination
"""Coordinate Alembic and first-use schema creation within a PostgreSQL schema."""

from __future__ import annotations

import time

from sqlalchemy import Connection, text

# Both forms use the same database-local two-integer namespace. Migrations can
# cross commits, while first-use ORM DDL fits in one transaction.
_SESSION = text(
    "SELECT pg_try_advisory_lock(hashtext('fluctara.schema'), hashtext(current_schema()))"
)
_TRANSACTION = text(
    "SELECT pg_try_advisory_xact_lock(hashtext('fluctara.schema'), hashtext(current_schema()))"
)


def lock_schema(connection: Connection, *, session: bool) -> None:
    """Acquire a schema writer lock on a connection with no pending changes.

    A migration owns a dedicated NullPool connection until it closes. A service
    connection releases its lock on commit or rollback before rejoining the pool.
    Honour a configured lock_timeout in milliseconds, or wait up to five minutes.
    """
    if connection.dialect.name != "postgresql":
        return
    timeout_ms = connection.exec_driver_sql(
        "SELECT setting::bigint FROM pg_settings WHERE name = 'lock_timeout'"
    ).scalar_one()
    deadline = time.monotonic() + (timeout_ms or 300_000) / 1000
    statement = _SESSION if session else _TRANSACTION
    while not connection.execute(statement).scalar_one():
        # A waiting transaction could retain an old snapshot that the current
        # writer needs to drain before a concurrent index build can complete.
        connection.rollback()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Timed out waiting for the PostgreSQL schema writer")
        time.sleep(min(0.1, remaining))
    if session:
        connection.commit()  # Alembic must start its own transaction.
