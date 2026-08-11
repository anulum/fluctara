# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Personal data field tombstone migration
"""Add value-free evidence for selective profile and context redaction.

Revision ID: e6f7a8b9c0d1
Revises: d5e6f7a8b9c0
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e6f7a8b9c0d1"
down_revision = "d5e6f7a8b9c0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create owner-scoped, value-free selective-deletion evidence."""

    op.create_table(
        "personal_data_field_tombstones",
        sa.Column("tombstone_id", sa.String(64), primary_key=True),
        sa.Column("owner_id", sa.String(128), nullable=False),
        sa.Column("domain", sa.String(32), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_sha256", sa.String(64), nullable=False),
        sa.Column("field_ids_json", sa.Text(), nullable=False),
        sa.Column("redacted_records", sa.Integer(), nullable=False),
        sa.Column("previous_revision", sa.Integer(), nullable=False),
        sa.Column("resulting_revision", sa.Integer(), nullable=False),
        sa.Column("prior_digest", sa.String(64), nullable=False),
        sa.Column("resulting_digest", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "uq_personal_field_tombstone_replay",
        "personal_data_field_tombstones",
        ["owner_id", "domain", "idempotency_key"],
        unique=True,
    )
    op.create_index(
        "ix_personal_field_tombstone_owner",
        "personal_data_field_tombstones",
        ["owner_id", "created_at"],
    )


def downgrade() -> None:
    """Remove only selective-deletion evidence."""

    op.drop_table("personal_data_field_tombstones")
