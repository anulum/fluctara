# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Add Outcome Registry
"""Add immutable outcome-registry revisions.

Revision ID: c5d6e7f8a9b0
Revises: c2d3e4f5a6b7
Create Date: 2026-08-27
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c5d6e7f8a9b0"
down_revision = "c2d3e4f5a6b7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the owner-scoped immutable registry table."""
    op.create_table(
        "outcome_registry_revisions",
        sa.Column("row_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("registry_id", sa.String(length=128), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("context_of_use", sa.String(length=256), nullable=False),
        sa.Column("registry_sha256", sa.String(length=64), nullable=False),
        sa.Column("registry_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("row_id"),
    )
    op.create_index(
        "uq_outcome_registry_owner_id_revision",
        "outcome_registry_revisions",
        ["owner_id", "registry_id", "revision"],
        unique=True,
    )
    op.create_index(
        "ix_outcome_registry_owner_context",
        "outcome_registry_revisions",
        ["owner_id", "context_of_use"],
    )


def downgrade() -> None:
    """Remove the registry table without touching other research records."""
    op.drop_index(
        "ix_outcome_registry_owner_context",
        table_name="outcome_registry_revisions",
    )
    op.drop_index(
        "uq_outcome_registry_owner_id_revision",
        table_name="outcome_registry_revisions",
    )
    op.drop_table("outcome_registry_revisions")
