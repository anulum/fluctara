# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — B8c9d0e1f2a3 Add Qualification Registry
"""Add immutable qualification claims and operator audit events.

Revision ID: b8c9d0e1f2a3
Revises: a7b8c9d0e1f2
Create Date: 2026-07-30
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b8c9d0e1f2a3"
down_revision = "a7b8c9d0e1f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create owner-scoped immutable claim and audit tables."""

    op.create_table(
        "qualification_claims",
        sa.Column("row_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("qualification_id", sa.String(length=128), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("target_sha256", sa.String(length=64), nullable=False),
        sa.Column("claim_sha256", sa.String(length=64), nullable=False),
        sa.Column("claim_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("row_id"),
        sa.UniqueConstraint("claim_sha256"),
    )
    op.create_index(
        "uq_qualification_owner_id_version",
        "qualification_claims",
        ["owner_id", "qualification_id", "version"],
        unique=True,
    )
    op.create_index(
        "ix_qualification_owner_status",
        "qualification_claims",
        ["owner_id", "status"],
    )
    op.create_index(
        "ix_qualification_owner_target",
        "qualification_claims",
        ["owner_id", "target_sha256"],
    )
    op.create_table(
        "qualification_audit_events",
        sa.Column("sequence", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("event_id", sa.String(length=128), nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("qualification_id", sa.String(length=128), nullable=False),
        sa.Column("claim_version", sa.Integer(), nullable=False),
        sa.Column("operator_id", sa.String(length=128), nullable=False),
        sa.Column("action", sa.String(length=128), nullable=False),
        sa.Column("from_status", sa.String(length=32), nullable=True),
        sa.Column("to_status", sa.String(length=32), nullable=False),
        sa.Column("reason_code", sa.String(length=128), nullable=False),
        sa.Column("evidence_ids_json", sa.Text(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("previous_event_sha256", sa.String(length=64), nullable=True),
        sa.Column("event_sha256", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("sequence"),
        sa.UniqueConstraint("event_id"),
        sa.UniqueConstraint("event_sha256"),
    )
    op.create_index(
        "ix_qualification_audit_owner_claim",
        "qualification_audit_events",
        ["owner_id", "qualification_id", "sequence"],
    )


def downgrade() -> None:
    """Remove qualification records without touching unrelated tables."""

    op.drop_index(
        "ix_qualification_audit_owner_claim",
        table_name="qualification_audit_events",
    )
    op.drop_table("qualification_audit_events")
    op.drop_index("ix_qualification_owner_target", table_name="qualification_claims")
    op.drop_index("ix_qualification_owner_status", table_name="qualification_claims")
    op.drop_index(
        "uq_qualification_owner_id_version",
        table_name="qualification_claims",
    )
    op.drop_table("qualification_claims")
