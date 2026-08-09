# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Secure Commerce Delivery Migration
"""Add digest-bound resumable delivery-ticket custody.

Revision ID: f2a3b4c5d6e7
Revises: e1f2a3b4c5d6
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f2a3b4c5d6e7"
down_revision = "e1f2a3b4c5d6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create token-free delivery-ticket and resumable-range custody."""

    op.create_table(
        "commerce_deliveries",
        sa.Column("row_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("merchant_id", sa.String(length=128), nullable=False),
        sa.Column("delivery_id", sa.String(length=128), nullable=False),
        sa.Column("entitlement_id", sa.String(length=128), nullable=False),
        sa.Column("subject_user_id", sa.String(length=128), nullable=False),
        sa.Column("asset_id", sa.String(length=128), nullable=False),
        sa.Column("token_sha256", sa.String(length=64), nullable=False),
        sa.Column("asset_sha256", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("request_count", sa.Integer(), nullable=False),
        sa.Column("snapshot_json", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("row_id"),
    )
    op.create_index(
        "uq_commerce_delivery_merchant_id",
        "commerce_deliveries",
        ["merchant_id", "delivery_id"],
        unique=True,
    )
    op.create_index(
        "uq_commerce_delivery_token",
        "commerce_deliveries",
        ["token_sha256"],
        unique=True,
    )
    op.create_index(
        "ix_commerce_delivery_subject",
        "commerce_deliveries",
        ["merchant_id", "subject_user_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_commerce_delivery_entitlement",
        "commerce_deliveries",
        ["merchant_id", "entitlement_id"],
        unique=False,
    )


def downgrade() -> None:
    """Remove only secure commerce delivery-ticket custody."""

    op.drop_table("commerce_deliveries")
