# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Aggregate user statistics ORM model
"""Append-only daily snapshot of aggregate account counts.

A row holds counts only: no address, identifier or other personal data. On
SQLite, the production database, the table refuses ``UPDATE`` and ``DELETE``
through triggers, so a day's figures cannot be rewritten after they were
recorded. The Alembic migration creates the triggers, and so do the DDL
listeners below for schemas built from the metadata. On other dialects the
application offers no update or delete path for this table, as with the other
append-only records.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import CheckConstraint, Connection, Date, DateTime, Integer, event
from sqlalchemy.orm import Mapped, mapped_column

from fluctara.db.orm.base import Base

#: Trigger statements that make ``user_statistics_snapshots`` append-only.
APPEND_ONLY_TRIGGERS = (
    "CREATE TRIGGER IF NOT EXISTS user_statistics_snapshots_no_update "
    "BEFORE UPDATE ON user_statistics_snapshots "
    "BEGIN SELECT RAISE(ABORT, 'user statistics snapshots are append-only'); END",
    "CREATE TRIGGER IF NOT EXISTS user_statistics_snapshots_no_delete "
    "BEFORE DELETE ON user_statistics_snapshots "
    "BEGIN SELECT RAISE(ABORT, 'user statistics snapshots are append-only'); END",
)


class UserStatisticsSnapshotRecord(Base):
    """One UTC day's aggregate account counts."""

    __tablename__ = "user_statistics_snapshots"
    __table_args__ = (
        CheckConstraint(
            "accounts_total >= 0 AND accounts_internal >= 0 AND accounts_external >= 0 "
            "AND external_email_verified >= 0 AND passkey_accounts >= 0 "
            "AND active_subscriptions >= 0",
            name="ck_user_statistics_non_negative",
        ),
        CheckConstraint(
            "accounts_internal + accounts_external = accounts_total",
            name="ck_user_statistics_partition",
        ),
    )

    taken_on: Mapped[date] = mapped_column(Date, primary_key=True)
    taken_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accounts_total: Mapped[int] = mapped_column(Integer, nullable=False)
    accounts_internal: Mapped[int] = mapped_column(Integer, nullable=False)
    accounts_external: Mapped[int] = mapped_column(Integer, nullable=False)
    external_email_verified: Mapped[int] = mapped_column(Integer, nullable=False)
    passkey_accounts: Mapped[int] = mapped_column(Integer, nullable=False)
    active_subscriptions: Mapped[int] = mapped_column(Integer, nullable=False)
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False)


def _create_append_only_triggers(_table: object, connection: Connection, **_: object) -> None:
    """Create the append-only triggers right after the table, on SQLite only."""
    if connection.dialect.name == "sqlite":
        for statement in APPEND_ONLY_TRIGGERS:
            connection.exec_driver_sql(statement)


event.listen(UserStatisticsSnapshotRecord.__table__, "after_create", _create_append_only_triggers)
