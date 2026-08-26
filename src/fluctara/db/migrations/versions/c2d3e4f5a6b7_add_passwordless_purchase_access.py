# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Passwordless Purchase Access Migration
"""Add encrypted payer custody and digest-only passwordless purchase access."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c2d3e4f5a6b7"
down_revision = "b1c2d3e4f5a6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create owner-scoped passwordless purchase access custody."""

    op.create_table(
        "commerce_purchase_access",
        sa.Column("row_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("merchant_id", sa.String(length=128), nullable=False),
        sa.Column("purchase_id", sa.String(length=128), nullable=False),
        sa.Column("order_id", sa.String(length=128), nullable=False),
        sa.Column("checkout_id", sa.String(length=128), nullable=True),
        sa.Column("email_digest", sa.String(length=64), nullable=False),
        sa.Column("email_ciphertext", sa.Text(), nullable=False),
        sa.Column("claim_token_ciphertext", sa.Text(), nullable=False),
        sa.Column("consent_json", sa.Text(), nullable=False),
        sa.Column("consent_sha256", sa.String(length=64), nullable=False),
        sa.Column("asset_id", sa.String(length=128), nullable=False),
        sa.Column("asset_sha256", sa.String(length=64), nullable=False),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("access_generation", sa.Integer(), server_default="0", nullable=False),
        sa.Column("access_token_digest", sa.String(length=64), nullable=True),
        sa.Column("access_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("session_generation", sa.Integer(), server_default="0", nullable=False),
        sa.Column("session_token_digest", sa.String(length=64), nullable=True),
        sa.Column("session_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("recovery_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("recovery_window_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("payer_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("row_id"),
    )
    op.create_index(
        "uq_commerce_purchase_access_id",
        "commerce_purchase_access",
        ["merchant_id", "purchase_id"],
        unique=True,
    )
    op.create_index(
        "uq_commerce_purchase_access_order",
        "commerce_purchase_access",
        ["merchant_id", "order_id"],
        unique=True,
    )
    op.create_index(
        "ix_commerce_purchase_access_email",
        "commerce_purchase_access",
        ["merchant_id", "email_digest", "created_at"],
        unique=False,
    )
    op.create_index(
        "uq_commerce_purchase_access_token",
        "commerce_purchase_access",
        ["access_token_digest"],
        unique=True,
    )
    op.create_index(
        "uq_commerce_purchase_session_token",
        "commerce_purchase_access",
        ["session_token_digest"],
        unique=True,
    )


def downgrade() -> None:
    """Remove passwordless purchase access custody without touching orders."""

    op.drop_index("uq_commerce_purchase_session_token", table_name="commerce_purchase_access")
    op.drop_index("uq_commerce_purchase_access_token", table_name="commerce_purchase_access")
    op.drop_index("ix_commerce_purchase_access_email", table_name="commerce_purchase_access")
    op.drop_index("uq_commerce_purchase_access_order", table_name="commerce_purchase_access")
    op.drop_index("uq_commerce_purchase_access_id", table_name="commerce_purchase_access")
    op.drop_table("commerce_purchase_access")
