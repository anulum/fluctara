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

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "f9a0b1c2d3e4"
down_revision = "c3d4e5f6a7b9"
branch_labels = None
depends_on = None


def _create_table_if_absent(existing: set[str], name: str, *columns: sa.Column[Any]) -> None:
    """Create ``name`` unless the application's own ``create_all`` already created it."""
    if name not in existing:
        op.create_table(name, *columns)


def _add_column_if_absent(batch_op: Any, present: set[str], column: sa.Column[Any]) -> None:
    """Add ``column`` unless the table already carries it."""
    if column.name not in present:
        batch_op.add_column(column)


def upgrade() -> None:
    """Create missing notification tables, add extended columns, and enforce non-null fields.

    The application creates every table its models register when it starts, so a database
    that has served the application already holds ``notification_preferences`` and
    ``notification_rules``. Each table, index and column is therefore created only when absent.
    """
    inspector = sa.inspect(op.get_bind())
    existing_tables = set(inspector.get_table_names())
    _create_table_if_absent(
        existing_tables,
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
    _create_table_if_absent(
        existing_tables,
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
    rule_indexes = {
        index["name"] for index in sa.inspect(op.get_bind()).get_indexes("notification_rules")
    }
    if "ix_notification_rules_user_active" not in rule_indexes:
        op.create_index(
            "ix_notification_rules_user_active",
            "notification_rules",
            ["user_id", "active"],
            unique=False,
        )
    notification_columns = {column["name"] for column in inspector.get_columns("notifications")}

    with op.batch_alter_table("notifications") as batch_op:
        _add_column_if_absent(
            batch_op,
            notification_columns,
            sa.Column("template_id", sa.String(length=128), nullable=False, server_default=""),
        )
        _add_column_if_absent(
            batch_op,
            notification_columns,
            sa.Column(
                "channels_json",
                sa.Text(),
                nullable=False,
                server_default='["in_app"]',
            ),
        )
        _add_column_if_absent(
            batch_op,
            notification_columns,
            sa.Column("priority", sa.String(length=32), nullable=False, server_default="normal"),
        )
        _add_column_if_absent(
            batch_op,
            notification_columns,
            sa.Column("status", sa.String(length=32), nullable=False, server_default="delivered"),
        )
        _add_column_if_absent(
            batch_op,
            notification_columns,
            sa.Column("category", sa.String(length=64), nullable=False, server_default="system"),
        )
        _add_column_if_absent(
            batch_op,
            notification_columns,
            sa.Column("metadata_json", sa.Text(), nullable=False, server_default="{}"),
        )
        _add_column_if_absent(
            batch_op,
            notification_columns,
            sa.Column("dismissed_at", sa.DateTime(timezone=True), nullable=True),
        )

    op.execute(
        "UPDATE generic_store "
        "SET data_json = COALESCE(data_json, '{}'), "
        "created_at = COALESCE(created_at, CURRENT_TIMESTAMP), "
        "updated_at = COALESCE(updated_at, CURRENT_TIMESTAMP) "
        "WHERE data_json IS NULL OR created_at IS NULL OR updated_at IS NULL"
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
        "created_at = COALESCE(created_at, CURRENT_TIMESTAMP) "
        "WHERE stages_json IS NULL OR created_at IS NULL"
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
        "submitted_at = COALESCE(submitted_at, CURRENT_TIMESTAMP) "
        "WHERE responses_json IS NULL OR submitted_at IS NULL"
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
