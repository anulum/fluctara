# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence Frame Store Migration
"""Add owner-scoped frame evidence and cutover receipts.

Revision ID: a3b4c5d6e7f8
Revises: f2a3b4c5d6e7
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a3b4c5d6e7f8"
down_revision = "f2a3b4c5d6e7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create frame, idempotency-key and migration-receipt tables."""

    op.create_table(
        "evidence_frame_keys",
        sa.Column("key_id", sa.String(length=32), nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("tenant_scope", sa.String(length=128), nullable=False),
        sa.Column("frame_id", sa.String(length=128), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload_sha256", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("key_id"),
    )
    op.create_index(
        "uq_evidence_frame_owner_identity",
        "evidence_frame_keys",
        ["owner_id", "tenant_scope", "frame_id"],
        unique=True,
    )
    op.create_index(
        "ix_evidence_frame_key_received",
        "evidence_frame_keys",
        ["owner_id", "tenant_scope", "received_at"],
        unique=False,
    )
    op.create_table(
        "evidence_frames",
        sa.Column("row_id", sa.String(length=32), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("tenant_scope", sa.String(length=128), nullable=False),
        sa.Column("frame_id", sa.String(length=128), nullable=False),
        sa.Column("stream_id", sa.String(length=128), nullable=False),
        sa.Column("frame_type", sa.String(length=16), nullable=False),
        sa.Column("source_id", sa.String(length=128), nullable=False),
        sa.Column("privacy_class", sa.String(length=32), nullable=False),
        sa.Column("time_role", sa.String(length=32), nullable=False),
        sa.Column("time_origin", sa.String(length=32), nullable=False),
        sa.Column("time_domain_id", sa.String(length=128), nullable=False),
        sa.Column("time_epoch_id", sa.String(length=128), nullable=False),
        sa.Column("time_ticks", sa.String(length=20), nullable=False),
        sa.Column("payload_sha256", sa.String(length=64), nullable=False),
        sa.Column("payload_json", sa.Text(), nullable=False),
        sa.Column("migration_id", sa.String(length=128), nullable=True),
        sa.PrimaryKeyConstraint("row_id", "received_at"),
    )
    op.create_index(
        "ix_evidence_frame_owner_stream_time",
        "evidence_frames",
        ["owner_id", "tenant_scope", "stream_id", "received_at"],
        unique=False,
    )
    op.create_index(
        "ix_evidence_frame_owner_type_time",
        "evidence_frames",
        ["owner_id", "frame_type", "received_at"],
        unique=False,
    )
    op.create_index(
        "ix_evidence_frame_migration", "evidence_frames", ["migration_id"], unique=False
    )
    op.create_table(
        "evidence_migrations",
        sa.Column("migration_id", sa.String(length=128), nullable=False),
        sa.Column("source_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("source_rows", sa.Integer(), nullable=False),
        sa.Column("imported_rows", sa.Integer(), nullable=False),
        sa.Column("source_sha256", sa.String(length=64), nullable=False),
        sa.Column("target_sha256", sa.String(length=64), nullable=True),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rolled_back_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("migration_id"),
    )


def downgrade() -> None:
    """Remove only the frame evidence-store schema."""

    op.drop_table("evidence_migrations")
    op.drop_table("evidence_frames")
    op.drop_table("evidence_frame_keys")
