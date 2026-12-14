# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Notification tables and ORM schema parity migration
"""Align notification tables, extended columns, and non-null constraints with ORM models.

Revision ID: f9a0b1c2d3e4
Revises: c3d4e5f6a7b9
Create Date: 2026-12-14
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f9a0b1c2d3e4"
down_revision = "c3d4e5f6a7b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create missing notification tables, add extended columns, and enforce non-null fields."""
    op.create_table(
        "notification_preferences",
        sa.Column(
            "user_id",
            sa.String(length=16),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "enabled_channels_json",
            sa.Text(),
            nullable=False,
            server_default='["in_app"]',
        ),
        sa.Column(
            "digest_frequency",
            sa.String(length=32),
            nullable=False,
            server_default="realtime",
        ),
        sa.Column("quiet_hours_start", sa.Integer(), nullable=True),
        sa.Column("quiet_hours_end", sa.Integer(), nullable=True),
        sa.Column(
            "muted_categories_json",
            sa.Text(),
            nullable=False,
            server_default="[]",
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_table(
        "notification_rules",
        sa.Column("id", sa.String(length=16), primary_key=True, nullable=False),
        sa.Column(
            "user_id",
            sa.String(length=16),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("conditions_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("template_id", sa.String(length=128), nullable=False),
        sa.Column(
            "channels_json",
            sa.Text(),
            nullable=False,
            server_default='["in_app","push"]',
        ),
        sa.Column("priority", sa.String(length=32), nullable=False, server_default="high"),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("cooldown_seconds", sa.Integer(), nullable=False, server_default="300"),
        sa.Column("last_fired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_notification_rules_user_active",
        "notification_rules",
        ["user_id", "active"],
        unique=False,
    )

    with op.batch_alter_table("notifications") as batch_op:
        batch_op.add_column(
            sa.Column("template_id", sa.String(length=128), nullable=False, server_default="")
        )
        batch_op.add_column(
            sa.Column(
                "channels_json",
                sa.Text(),
                nullable=False,
                server_default='["in_app"]',
            )
        )
        batch_op.add_column(
            sa.Column("priority", sa.String(length=32), nullable=False, server_default="normal")
        )
        batch_op.add_column(
            sa.Column("status", sa.String(length=32), nullable=False, server_default="delivered")
        )
        batch_op.add_column(
            sa.Column("category", sa.String(length=64), nullable=False, server_default="system")
        )
        batch_op.add_column(
            sa.Column("metadata_json", sa.Text(), nullable=False, server_default="{}")
        )
        batch_op.add_column(sa.Column("dismissed_at", sa.DateTime(timezone=True), nullable=True))

    op.execute(
        "UPDATE generic_store "
        "SET data_json = COALESCE(data_json, '{}'), "
        "created_at = COALESCE(created_at, CURRENT_TIMESTAMP), "
        "updated_at = COALESCE(updated_at, CURRENT_TIMESTAMP)"
    )
    with op.batch_alter_table("generic_store") as batch_op:
        batch_op.alter_column(
            "data_json",
            existing_type=sa.Text(),
            nullable=False,
            existing_server_default="{}",
        )
        batch_op.alter_column(
            "created_at",
            existing_type=sa.DateTime(timezone=True),
            nullable=False,
            existing_server_default=sa.func.now(),
        )
        batch_op.alter_column(
            "updated_at",
            existing_type=sa.DateTime(timezone=True),
            nullable=False,
            existing_server_default=sa.func.now(),
        )

    op.execute(
        "UPDATE notification_escalation_policies "
        "SET stages_json = COALESCE(stages_json, '[]'), "
        "created_at = COALESCE(created_at, CURRENT_TIMESTAMP)"
    )
    with op.batch_alter_table("notification_escalation_policies") as batch_op:
        batch_op.alter_column(
            "stages_json",
            existing_type=sa.Text(),
            nullable=False,
            existing_server_default="[]",
        )
        batch_op.alter_column(
            "created_at",
            existing_type=sa.DateTime(timezone=True),
            nullable=False,
            existing_server_default=sa.func.now(),
        )

    op.execute(
        "UPDATE questionnaire_responses "
        "SET responses_json = COALESCE(responses_json, '{}'), "
        "submitted_at = COALESCE(submitted_at, CURRENT_TIMESTAMP)"
    )
    with op.batch_alter_table("questionnaire_responses") as batch_op:
        batch_op.alter_column(
            "responses_json",
            existing_type=sa.Text(),
            nullable=False,
            existing_server_default="{}",
        )
        batch_op.alter_column(
            "submitted_at",
            existing_type=sa.DateTime(timezone=True),
            nullable=False,
            existing_server_default=sa.func.now(),
        )


def downgrade() -> None:
    """Restore previous nullability and remove the added notification schema elements."""
    with op.batch_alter_table("questionnaire_responses") as batch_op:
        batch_op.alter_column(
            "submitted_at",
            existing_type=sa.DateTime(timezone=True),
            nullable=True,
            existing_server_default=sa.func.now(),
        )
        batch_op.alter_column(
            "responses_json",
            existing_type=sa.Text(),
            nullable=True,
            existing_server_default="{}",
        )

    with op.batch_alter_table("notification_escalation_policies") as batch_op:
        batch_op.alter_column(
            "created_at",
            existing_type=sa.DateTime(timezone=True),
            nullable=True,
            existing_server_default=sa.func.now(),
        )
        batch_op.alter_column(
            "stages_json",
            existing_type=sa.Text(),
            nullable=True,
            existing_server_default="[]",
        )

    with op.batch_alter_table("generic_store") as batch_op:
        batch_op.alter_column(
            "updated_at",
            existing_type=sa.DateTime(timezone=True),
            nullable=True,
            existing_server_default=sa.func.now(),
        )
        batch_op.alter_column(
            "created_at",
            existing_type=sa.DateTime(timezone=True),
            nullable=True,
            existing_server_default=sa.func.now(),
        )
        batch_op.alter_column(
            "data_json",
            existing_type=sa.Text(),
            nullable=True,
            existing_server_default="{}",
        )

    with op.batch_alter_table("notifications") as batch_op:
        batch_op.drop_column("dismissed_at")
        batch_op.drop_column("metadata_json")
        batch_op.drop_column("category")
        batch_op.drop_column("status")
        batch_op.drop_column("priority")
        batch_op.drop_column("channels_json")
        batch_op.drop_column("template_id")

    op.drop_index("ix_notification_rules_user_active", table_name="notification_rules")
    op.drop_table("notification_rules")
    op.drop_table("notification_preferences")
