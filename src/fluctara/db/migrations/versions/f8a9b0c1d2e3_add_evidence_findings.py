# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence Findings Migration
"""Add authenticated append-only evidence-finding heads and revisions."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f8a9b0c1d2e3"
down_revision = "e7f8a9b0c1d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create owner-scoped finding heads and immutable revision storage."""
    op.create_table(
        "evidence_finding_heads",
        sa.Column("row_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("finding_id", sa.String(length=128), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("request_digest", sa.String(length=71), nullable=False),
        sa.Column("subject_ref", sa.String(length=40), nullable=False),
        sa.Column("current_revision", sa.Integer(), nullable=False),
        sa.Column("current_digest", sa.String(length=71), nullable=False),
        sa.Column("current_revision_mac", sa.String(length=64), nullable=False),
        sa.Column("head_mac", sa.String(length=64), nullable=False),
        sa.Column("integrity_key_id", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("row_id"),
    )
    op.create_index(
        "uq_evidence_finding_owner_id",
        "evidence_finding_heads",
        ["owner_id", "finding_id"],
        unique=True,
    )
    op.create_index(
        "uq_evidence_finding_owner_idempotency",
        "evidence_finding_heads",
        ["owner_id", "idempotency_key"],
        unique=True,
    )
    op.create_index(
        "ix_evidence_finding_owner_updated",
        "evidence_finding_heads",
        ["owner_id", "updated_at", "finding_id"],
        unique=False,
    )
    op.create_table(
        "evidence_finding_revisions",
        sa.Column("row_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("finding_id", sa.String(length=128), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("revision_json", sa.Text(), nullable=False),
        sa.Column("revision_digest", sa.String(length=71), nullable=False),
        sa.Column("previous_digest", sa.String(length=71), nullable=True),
        sa.Column("previous_mac", sa.String(length=64), nullable=False),
        sa.Column("revision_mac", sa.String(length=64), nullable=False),
        sa.Column("integrity_key_id", sa.String(length=16), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("row_id"),
    )
    op.create_index(
        "uq_evidence_finding_revision",
        "evidence_finding_revisions",
        ["owner_id", "finding_id", "revision"],
        unique=True,
    )
    op.create_index(
        "ix_evidence_finding_history",
        "evidence_finding_revisions",
        ["owner_id", "finding_id", "revision"],
        unique=False,
    )


def downgrade() -> None:
    """Remove empty finding tables and refuse destructive populated rollback."""
    connection = op.get_bind()
    finding_count = connection.scalar(sa.text("SELECT COUNT(*) FROM evidence_finding_heads"))
    revision_count = connection.scalar(sa.text("SELECT COUNT(*) FROM evidence_finding_revisions"))
    if finding_count or revision_count:
        raise RuntimeError(
            "evidence findings must be exported and explicitly removed before downgrade"
        )
    op.drop_index("ix_evidence_finding_history", table_name="evidence_finding_revisions")
    op.drop_index("uq_evidence_finding_revision", table_name="evidence_finding_revisions")
    op.drop_table("evidence_finding_revisions")
    op.drop_index("ix_evidence_finding_owner_updated", table_name="evidence_finding_heads")
    op.drop_index("uq_evidence_finding_owner_idempotency", table_name="evidence_finding_heads")
    op.drop_index("uq_evidence_finding_owner_id", table_name="evidence_finding_heads")
    op.drop_table("evidence_finding_heads")
