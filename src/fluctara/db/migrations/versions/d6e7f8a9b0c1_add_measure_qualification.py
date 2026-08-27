# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Add Measure Qualification Pipeline
"""Add immutable measure-qualification revisions.

Revision ID: d6e7f8a9b0c1
Revises: c5d6e7f8a9b0
Create Date: 2026-08-27
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d6e7f8a9b0c1"
down_revision = "c5d6e7f8a9b0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the owner-scoped immutable measure-qualification table."""
    op.create_table(
        "measure_qualification_revisions",
        sa.Column("row_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("measure_qualification_id", sa.String(length=128), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("qualification_id", sa.String(length=128), nullable=False),
        sa.Column("context_of_use", sa.String(length=512), nullable=False),
        sa.Column("revision_sha256", sa.String(length=64), nullable=False),
        sa.Column("revision_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("row_id"),
    )
    op.create_index(
        "uq_measure_qualification_owner_id_revision",
        "measure_qualification_revisions",
        ["owner_id", "measure_qualification_id", "revision"],
        unique=True,
    )
    op.create_index(
        "ix_measure_qualification_owner_base_claim",
        "measure_qualification_revisions",
        ["owner_id", "qualification_id"],
    )
    op.create_index(
        "ix_measure_qualification_owner_context",
        "measure_qualification_revisions",
        ["owner_id", "context_of_use"],
    )


def downgrade() -> None:
    """Remove only the measure-qualification pipeline table."""
    op.drop_index(
        "ix_measure_qualification_owner_context",
        table_name="measure_qualification_revisions",
    )
    op.drop_index(
        "ix_measure_qualification_owner_base_claim",
        table_name="measure_qualification_revisions",
    )
    op.drop_index(
        "uq_measure_qualification_owner_id_revision",
        table_name="measure_qualification_revisions",
    )
    op.drop_table("measure_qualification_revisions")
