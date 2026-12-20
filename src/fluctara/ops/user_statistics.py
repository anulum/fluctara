# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Aggregate user statistics
"""Count registered accounts, keep one aggregate snapshot per day, and publish part of it.

The counts come from the auth store (accounts and passkeys) and the billing
store (access grants and subscriptions). Both are opened read-only, and the
counting runs inside SQLite, so no address or identifier ever reaches Python.

An account is *internal* when its address holds a permanent team grant, that is
a grant whose reason starts with ``permanent_`` (owner, administrator and author
grants). Every other account is *external*. The public figure is the number of
external accounts, so team accounts never inflate it.

Snapshots are append-only: one row per UTC day, written once. A second run on
the same day keeps the first row and reports it.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from fluctara.db.orm.user_statistics import UserStatisticsSnapshotRecord

#: Reason prefix of the permanent team grants that mark an account as internal.
INTERNAL_GRANT_REASON_PREFIX: Final = "permanent_"
#: Subscription states that count as active.
ACTIVE_SUBSCRIPTION_STATES: Final = ("active", "trialing")
#: Version of the snapshot row layout.
SNAPSHOT_SCHEMA_VERSION: Final = 1
#: Name of the public response schema.
PUBLIC_STATISTICS_SCHEMA: Final = "fluctara.public-statistics.v1"


class UserStatisticsUnavailable(RuntimeError):
    """A store the counts need is missing or unreadable, so no snapshot is taken."""


@dataclass(frozen=True)
class UserStatisticsCounts:
    """Aggregate account counts. No field identifies a person."""

    accounts_total: int
    accounts_internal: int
    external_email_verified: int
    passkey_accounts: int
    active_subscriptions: int

    @property
    def accounts_external(self) -> int:
        """Registered accounts that hold no permanent team grant."""
        return self.accounts_total - self.accounts_internal


def _read_only_uri(path: Path) -> str:
    """Return a SQLite URI that opens ``path`` read-only and never creates it.

    :meth:`pathlib.Path.as_uri` percent-encodes the path. Formatted as ``file:<path>`` a ``?``
    or ``#`` in the path would start the URI's query or fragment, so SQLite would open, and
    with ``mode=ro`` lost even create, a truncated path.
    """
    return path.resolve().as_uri() + "?mode=ro"


# Fixed statements: the only values that vary are bound parameters.
_MAIN_TABLE = "SELECT 1 FROM main.sqlite_master WHERE type = 'table' AND name = ?"
_BILLING_TABLE = "SELECT 1 FROM billing.sqlite_master WHERE type = 'table' AND name = ?"
_COUNT_ACCOUNTS = "SELECT COUNT(*) FROM main.users"
_COUNT_INTERNAL = (
    "SELECT COUNT(*) FROM main.users AS u WHERE lower(u.email) IN "
    "(SELECT lower(g.email) FROM billing.grants AS g WHERE substr(g.reason, 1, ?) = ?)"
)
_COUNT_EXTERNAL_VERIFIED = (
    "SELECT COUNT(*) FROM main.users AS u WHERE u.email_verified_at IS NOT NULL "
    "AND lower(u.email) NOT IN "
    "(SELECT lower(g.email) FROM billing.grants AS g WHERE substr(g.reason, 1, ?) = ?)"
)
_COUNT_PASSKEY_ACCOUNTS = (
    "SELECT COUNT(DISTINCT p.user_id) FROM main.passkey_credentials AS p "
    "JOIN main.users AS u ON u.id = p.user_id"
)
_COUNT_ACTIVE_SUBSCRIPTIONS = "SELECT COUNT(*) FROM billing.subscriptions WHERE status IN (?, ?)"


def _has_table(conn: sqlite3.Connection, statement: str, table: str) -> bool:
    """Whether the table probe ``statement`` finds ``table``."""
    return conn.execute(statement, (table,)).fetchone() is not None


def count_user_statistics(auth_db: Path, billing_db: Path) -> UserStatisticsCounts:
    """Count accounts in ``auth_db`` against the grants and subscriptions in ``billing_db``.

    Parameters
    ----------
    auth_db : Path
        Authentication database containing the user records.
    billing_db : Path
        Billing database containing grants and subscriptions.

    Returns
    -------
    UserStatisticsCounts
        Account and subscription totals across both databases.

    Raises
    ------
    UserStatisticsUnavailable
        Either file is missing or unreadable, the auth store lacks a users
        table, or the billing store lacks a grants table.
    """
    for path in (auth_db, billing_db):
        if not path.is_file():
            raise UserStatisticsUnavailable(f"store not found: {path.name}")
    prefix = (len(INTERNAL_GRANT_REASON_PREFIX), INTERNAL_GRANT_REASON_PREFIX)
    conn = sqlite3.connect(_read_only_uri(auth_db), uri=True)
    try:
        conn.execute("ATTACH DATABASE ? AS billing", (_read_only_uri(billing_db),))
        if not _has_table(conn, _MAIN_TABLE, "users"):
            raise UserStatisticsUnavailable("auth store has no users table")
        if not _has_table(conn, _BILLING_TABLE, "grants"):
            raise UserStatisticsUnavailable("billing store has no grants table")
        accounts_total = conn.execute(_COUNT_ACCOUNTS).fetchone()[0]
        accounts_internal = conn.execute(_COUNT_INTERNAL, prefix).fetchone()[0]
        external_verified = conn.execute(_COUNT_EXTERNAL_VERIFIED, prefix).fetchone()[0]
        passkey_accounts = 0
        if _has_table(conn, _MAIN_TABLE, "passkey_credentials"):
            passkey_accounts = conn.execute(_COUNT_PASSKEY_ACCOUNTS).fetchone()[0]
        active_subscriptions = 0
        if _has_table(conn, _BILLING_TABLE, "subscriptions"):
            active_subscriptions = conn.execute(
                _COUNT_ACTIVE_SUBSCRIPTIONS, ACTIVE_SUBSCRIPTION_STATES
            ).fetchone()[0]
    except sqlite3.Error as exc:
        raise UserStatisticsUnavailable(f"store query failed: {exc}") from exc
    finally:
        conn.close()
    return UserStatisticsCounts(
        accounts_total=int(accounts_total),
        accounts_internal=int(accounts_internal),
        external_email_verified=int(external_verified),
        passkey_accounts=int(passkey_accounts),
        active_subscriptions=int(active_subscriptions),
    )


@dataclass(frozen=True)
class SnapshotOutcome:
    """The snapshot for one UTC day and whether this call wrote it."""

    record: UserStatisticsSnapshotRecord
    created: bool


def record_daily_snapshot(
    session: Session, counts: UserStatisticsCounts, now: datetime
) -> SnapshotOutcome:
    """Write the snapshot for the UTC day of ``now``, unless that day already has one.

    ``now`` must be timezone-aware. The existing row of the day is never changed.
    """
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    taken_at = now.astimezone(UTC)
    taken_on = taken_at.date()
    existing = session.scalars(
        select(UserStatisticsSnapshotRecord).where(
            UserStatisticsSnapshotRecord.taken_on == taken_on
        )
    ).first()
    if existing is not None:
        return SnapshotOutcome(existing, created=False)
    record = UserStatisticsSnapshotRecord(
        taken_on=taken_on,
        taken_at=taken_at,
        accounts_total=counts.accounts_total,
        accounts_internal=counts.accounts_internal,
        accounts_external=counts.accounts_external,
        external_email_verified=counts.external_email_verified,
        passkey_accounts=counts.passkey_accounts,
        active_subscriptions=counts.active_subscriptions,
        schema_version=SNAPSHOT_SCHEMA_VERSION,
    )
    session.add(record)
    session.commit()
    return SnapshotOutcome(record, created=True)


def public_statistics(session: Session) -> dict[str, object]:
    """Return the public subset of the newest snapshot.

    Before the first snapshot both values are ``None``; nothing is estimated.
    """
    latest = session.scalars(
        select(UserStatisticsSnapshotRecord).order_by(UserStatisticsSnapshotRecord.taken_on.desc())
    ).first()
    as_of: date | None = latest.taken_on if latest is not None else None
    return {
        "as_of": as_of.isoformat() if as_of is not None else None,
        "registered_users": latest.accounts_external if latest is not None else None,
        "schema": PUBLIC_STATISTICS_SCHEMA,
    }


def run_snapshot_command(now: datetime | None = None) -> int:
    """Take today's snapshot from the configured stores and print the counts.

    Returns 0 when the day's snapshot exists after the call, whether this run wrote
    it or found it, and 2 when a store is unavailable. Only counts are printed.
    """
    from fluctara.config import auth_db_path, billing_db_path
    from fluctara.db.engine import get_session

    try:
        counts = count_user_statistics(Path(auth_db_path()), Path(billing_db_path()))
    except UserStatisticsUnavailable as exc:
        print(f"User statistics unavailable: {exc}", file=sys.stderr)
        return 2
    session = get_session()
    try:
        outcome = record_daily_snapshot(session, counts, now or datetime.now(UTC))
        record = outcome.record
        print(
            json.dumps(
                {
                    "taken_on": record.taken_on.isoformat(),
                    "created": outcome.created,
                    "accounts_total": record.accounts_total,
                    "accounts_internal": record.accounts_internal,
                    "accounts_external": record.accounts_external,
                    "external_email_verified": record.external_email_verified,
                    "passkey_accounts": record.passkey_accounts,
                    "active_subscriptions": record.active_subscriptions,
                },
                sort_keys=True,
            )
        )
    finally:
        session.close()
    return 0
