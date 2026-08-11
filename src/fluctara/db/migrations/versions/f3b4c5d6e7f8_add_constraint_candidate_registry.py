# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Constraint candidate registry migration
"""Add immutable owner-scoped compiler candidate custody.

Revision ID: f3b4c5d6e7f8
Revises: e6f7a8b9c0d1
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f3b4c5d6e7f8"
down_revision = "e6f7a8b9c0d1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create immutable owner-scoped candidate registrations."""

    op.create_table(
        "constraint_candidates",
        sa.Column("row_id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("owner_id", sa.String(128), nullable=False),
        sa.Column("candidate_id", sa.String(128), nullable=False),
        sa.Column("programme_id", sa.String(128), nullable=False),
        sa.Column("programme_version", sa.String(128), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_sha256", sa.String(64), nullable=False),
        sa.Column("registration_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "uq_constraint_candidate_owner_id",
        "constraint_candidates",
        ["owner_id", "candidate_id"],
        unique=True,
    )
    op.create_index(
        "uq_constraint_candidate_owner_replay",
        "constraint_candidates",
        ["owner_id", "idempotency_key"],
        unique=True,
    )
    op.create_index(
        "ix_constraint_candidate_programme",
        "constraint_candidates",
        ["owner_id", "programme_id", "programme_version"],
    )


def downgrade() -> None:
    """Remove only the immutable candidate registry."""

    op.drop_table("constraint_candidates")
