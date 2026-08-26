# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Experimental Lab migration
"""Add private COSMIC Lab roots, immutable revisions and deletion evidence.

Revision ID: b1c2d3e4f5a6
Revises: a4b5c6d7e8f9
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b1c2d3e4f5a6"
down_revision = "a4b5c6d7e8f9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create owner roots, encrypted revision custody and value-free tombstones."""

    op.create_table(
        "cosmic_lab_explorations",
        sa.Column("row_id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("exploration_id", sa.String(128), nullable=False),
        sa.Column("owner_id", sa.String(128), nullable=False),
        sa.Column("current_revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "uq_cosmic_lab_owner_id",
        "cosmic_lab_explorations",
        ["owner_id", "exploration_id"],
        unique=True,
    )
    op.create_index(
        "ix_cosmic_lab_owner_updated",
        "cosmic_lab_explorations",
        ["owner_id", "updated_at", "exploration_id"],
    )
    op.create_table(
        "cosmic_lab_revisions",
        sa.Column("row_id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("exploration_id", sa.String(128), nullable=False),
        sa.Column("owner_id", sa.String(128), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_sha256", sa.String(64), nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("snapshot_ciphertext", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "uq_cosmic_lab_revision",
        "cosmic_lab_revisions",
        ["owner_id", "exploration_id", "revision"],
        unique=True,
    )
    op.create_index(
        "uq_cosmic_lab_replay",
        "cosmic_lab_revisions",
        ["owner_id", "idempotency_key"],
        unique=True,
    )
    op.create_table(
        "cosmic_lab_tombstones",
        sa.Column("row_id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("exploration_id", sa.String(128), nullable=False),
        sa.Column("owner_id", sa.String(128), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_sha256", sa.String(64), nullable=False),
        sa.Column("deleted_revisions", sa.Integer(), nullable=False),
        sa.Column("final_content_sha256", sa.String(64), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "uq_cosmic_lab_delete_replay",
        "cosmic_lab_tombstones",
        ["owner_id", "idempotency_key"],
        unique=True,
    )


def downgrade() -> None:
    """Remove only COSMIC Lab tables in dependency-safe order."""

    op.drop_table("cosmic_lab_tombstones")
    op.drop_table("cosmic_lab_revisions")
    op.drop_table("cosmic_lab_explorations")
