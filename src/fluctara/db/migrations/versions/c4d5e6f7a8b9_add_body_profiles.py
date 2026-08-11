# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Body and sensory profile migration
"""Add encrypted, append-only Body and Sensory Profile snapshots.

Revision ID: c4d5e6f7a8b9
Revises: b4c5d6e7f8a9
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c4d5e6f7a8b9"
down_revision = "b4c5d6e7f8a9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create stable owner identities and encrypted revision history."""

    op.create_table(
        "body_profiles",
        sa.Column("profile_id", sa.String(64), primary_key=True),
        sa.Column("owner_id", sa.String(128), nullable=False),
        sa.Column("current_revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("uq_body_profile_owner", "body_profiles", ["owner_id"], unique=True)
    op.create_table(
        "body_profile_revisions",
        sa.Column("row_id", sa.String(32), primary_key=True),
        sa.Column("profile_id", sa.String(64), nullable=False),
        sa.Column("owner_id", sa.String(128), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("schema_version", sa.String(64), nullable=False),
        sa.Column("notice_version", sa.String(64), nullable=False),
        sa.Column("purpose_id", sa.String(64), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_sha256", sa.String(64), nullable=False),
        sa.Column("fields_ciphertext", sa.Text(), nullable=False),
        sa.Column("field_ids_json", sa.Text(), nullable=False),
        sa.Column("previous_digest", sa.String(64), nullable=True),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "uq_body_profile_revision",
        "body_profile_revisions",
        ["profile_id", "revision"],
        unique=True,
    )
    op.create_index(
        "uq_body_profile_replay",
        "body_profile_revisions",
        ["owner_id", "idempotency_key"],
        unique=True,
    )
    op.create_index(
        "ix_body_profile_owner_created",
        "body_profile_revisions",
        ["owner_id", "created_at"],
    )
    op.create_index("uq_body_profile_digest", "body_profile_revisions", ["digest"], unique=True)


def downgrade() -> None:
    """Remove only Body and Sensory Profile persistence."""

    op.drop_table("body_profile_revisions")
    op.drop_table("body_profiles")
