# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Add Self-Tracking Studies
"""Add frozen study protocols, schedule observations, and events.

Revision ID: e7f8a9b0c1d2
Revises: d6e7f8a9b0c1
Create Date: 2026-08-27
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e7f8a9b0c1d2"
down_revision = "d6e7f8a9b0c1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the owner-scoped self-tracking study tables."""

    op.create_table(
        "self_tracking_studies",
        sa.Column("row_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("study_id", sa.String(length=128), nullable=False),
        sa.Column("protocol_sha256", sa.String(length=64), nullable=False),
        sa.Column("protocol_json", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("stopped_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("row_id"),
    )
    op.create_index(
        "uq_self_tracking_owner_id",
        "self_tracking_studies",
        ["owner_id", "study_id"],
        unique=True,
    )
    op.create_index(
        "ix_self_tracking_owner_updated",
        "self_tracking_studies",
        ["owner_id", "updated_at", "study_id"],
    )
    op.create_table(
        "self_tracking_periods",
        sa.Column("row_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("study_id", sa.String(length=128), nullable=False),
        sa.Column("period_index", sa.Integer(), nullable=False),
        sa.Column("phase", sa.String(length=32), nullable=False),
        sa.Column("plan_json", sa.Text(), nullable=False),
        sa.Column("observation_json", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("row_id"),
    )
    op.create_index(
        "uq_self_tracking_period",
        "self_tracking_periods",
        ["owner_id", "study_id", "period_index"],
        unique=True,
    )
    op.create_index(
        "ix_self_tracking_period_study",
        "self_tracking_periods",
        ["owner_id", "study_id", "period_index"],
    )
    op.create_table(
        "self_tracking_events",
        sa.Column("row_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("study_id", sa.String(length=128), nullable=False),
        sa.Column("event_id", sa.String(length=128), nullable=False),
        sa.Column("event_json", sa.Text(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("row_id"),
    )
    op.create_index(
        "uq_self_tracking_event_id",
        "self_tracking_events",
        ["event_id"],
        unique=True,
    )
    op.create_index(
        "ix_self_tracking_event_study",
        "self_tracking_events",
        ["owner_id", "study_id", "occurred_at"],
    )


def downgrade() -> None:
    """Remove only the self-tracking study tables."""

    op.drop_index("ix_self_tracking_event_study", table_name="self_tracking_events")
    op.drop_index("uq_self_tracking_event_id", table_name="self_tracking_events")
    op.drop_table("self_tracking_events")
    op.drop_index("ix_self_tracking_period_study", table_name="self_tracking_periods")
    op.drop_index("uq_self_tracking_period", table_name="self_tracking_periods")
    op.drop_table("self_tracking_periods")
    op.drop_index("ix_self_tracking_owner_updated", table_name="self_tracking_studies")
    op.drop_index("uq_self_tracking_owner_id", table_name="self_tracking_studies")
    op.drop_table("self_tracking_studies")
