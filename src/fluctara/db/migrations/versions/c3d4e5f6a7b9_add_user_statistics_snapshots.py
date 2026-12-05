# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Aggregate user statistics snapshot migration
"""Add the append-only daily user statistics snapshot table.

Revision ID: c3d4e5f6a7b9
Revises: e2f3a4b5c6d7
Create Date: 2026-12-04
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

from fluctara.db.orm.user_statistics import APPEND_ONLY_TRIGGERS

revision = "c3d4e5f6a7b9"
down_revision = "e2f3a4b5c6d7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the snapshot table and, on SQLite, the triggers that keep it append-only."""
    op.create_table(
        "user_statistics_snapshots",
        sa.Column("taken_on", sa.Date(), primary_key=True),
        sa.Column("taken_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accounts_total", sa.Integer(), nullable=False),
        sa.Column("accounts_internal", sa.Integer(), nullable=False),
        sa.Column("accounts_external", sa.Integer(), nullable=False),
        sa.Column("external_email_verified", sa.Integer(), nullable=False),
        sa.Column("passkey_accounts", sa.Integer(), nullable=False),
        sa.Column("active_subscriptions", sa.Integer(), nullable=False),
        sa.Column("schema_version", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "accounts_total >= 0 AND accounts_internal >= 0 AND accounts_external >= 0 "
            "AND external_email_verified >= 0 AND passkey_accounts >= 0 "
            "AND active_subscriptions >= 0",
            name="ck_user_statistics_non_negative",
        ),
        sa.CheckConstraint(
            "accounts_internal + accounts_external = accounts_total",
            name="ck_user_statistics_partition",
        ),
    )
    if op.get_bind().dialect.name == "sqlite":
        for statement in APPEND_ONLY_TRIGGERS:
            op.execute(statement)


def downgrade() -> None:
    """Drop the snapshot table together with its triggers."""
    op.drop_table("user_statistics_snapshots")
