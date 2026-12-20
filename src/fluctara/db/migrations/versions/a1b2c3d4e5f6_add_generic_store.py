# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — A1b2c3d4e5f6 Add Generic Store
"""Add generic_store table for PersistentEngineMixin.

Revision ID: a1b2c3d4e5f6
Revises: 882bcf62f48f
Create Date: 2026-03-25
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a1b2c3d4e5f6"
down_revision = "882bcf62f48f"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create generic storage and its user and engine indexes."""
    op.create_table(
        "generic_store",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("engine", sa.String(64), nullable=False),
        sa.Column("entity_type", sa.String(64), nullable=False),
        sa.Column("entity_id", sa.String(128), nullable=False),
        sa.Column("user_id", sa.String(16), nullable=True),
        sa.Column("data_json", sa.Text, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_gs_engine_type", "generic_store", ["engine", "entity_type"])
    op.create_index("ix_gs_user", "generic_store", ["user_id"])


def downgrade() -> None:
    """Drop the generic store and its lookup indexes."""
    op.drop_index("ix_gs_user", table_name="generic_store")
    op.drop_index("ix_gs_engine_type", table_name="generic_store")
    op.drop_table("generic_store")
