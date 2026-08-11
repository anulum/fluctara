# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Context profile migration
"""Add encrypted short-retention context profiles and events.

Revision ID: d5e6f7a8b9c0
Revises: c4d5e6f7a8b9
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d5e6f7a8b9c0"
down_revision = "c4d5e6f7a8b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create context stream identities and encrypted expiring events."""

    op.create_table(
        "context_profiles",
        sa.Column("context_id", sa.String(64), primary_key=True),
        sa.Column("owner_id", sa.String(128), nullable=False),
        sa.Column("current_revision", sa.Integer(), nullable=False),
        sa.Column("current_digest", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("uq_context_profile_owner", "context_profiles", ["owner_id"], unique=True)
    op.create_table(
        "context_events",
        sa.Column("event_id", sa.String(32), primary_key=True),
        sa.Column("context_id", sa.String(64), nullable=False),
        sa.Column("owner_id", sa.String(128), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("schema_version", sa.String(64), nullable=False),
        sa.Column("notice_version", sa.String(64), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_sha256", sa.String(64), nullable=False),
        sa.Column("fields_ciphertext", sa.Text(), nullable=False),
        sa.Column("field_ids_json", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("previous_digest", sa.String(64), nullable=True),
        sa.Column("digest", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "uq_context_event_revision",
        "context_events",
        ["context_id", "revision"],
        unique=True,
    )
    op.create_index(
        "uq_context_event_replay",
        "context_events",
        ["owner_id", "idempotency_key"],
        unique=True,
    )
    op.create_index(
        "ix_context_event_retention",
        "context_events",
        ["owner_id", "expires_at"],
    )
    op.create_index("uq_context_event_digest", "context_events", ["digest"], unique=True)


def downgrade() -> None:
    """Remove only the context event and profile tables."""

    op.drop_table("context_events")
    op.drop_table("context_profiles")
