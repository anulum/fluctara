# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — E5f6a7b8c9d0 Add Notification Escalation Policies
"""Add durable notification escalation policies.

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-06-27
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e5f6a7b8c9d0"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the non-destructive escalation policy table and owner index."""
    op.create_table(
        "notification_escalation_policies",
        sa.Column("id", sa.String(16), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(16),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("stages_json", sa.Text, server_default="[]"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index(
        "ix_notification_escalation_user_created",
        "notification_escalation_policies",
        ["user_id", "created_at"],
    )


def downgrade() -> None:
    """Drop the escalation policy table for explicit rollback operations."""
    op.drop_index(
        "ix_notification_escalation_user_created",
        table_name="notification_escalation_policies",
    )
    op.drop_table("notification_escalation_policies")
