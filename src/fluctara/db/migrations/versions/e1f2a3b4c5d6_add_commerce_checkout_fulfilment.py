# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Commerce Checkout Fulfilment Migration
"""Add test-mode checkout and signed provider-event recovery custody.

Revision ID: e1f2a3b4c5d6
Revises: d0e1f2a3b4c5
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e1f2a3b4c5d6"
down_revision = "d0e1f2a3b4c5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create checkout snapshots and the signed-event recovery journal."""

    op.create_table(
        "commerce_checkouts",
        sa.Column("row_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("merchant_id", sa.String(length=128), nullable=False),
        sa.Column("checkout_id", sa.String(length=128), nullable=False),
        sa.Column("order_id", sa.String(length=128), nullable=False),
        sa.Column("attempt_id", sa.String(length=128), nullable=False),
        sa.Column("customer_id", sa.String(length=128), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("provider_checkout_id", sa.String(length=256), nullable=False),
        sa.Column("provider_product_id", sa.String(length=256), nullable=False),
        sa.Column("snapshot_json", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("row_id"),
        sa.UniqueConstraint("attempt_id"),
    )
    op.create_index(
        "uq_commerce_checkout_merchant_id",
        "commerce_checkouts",
        ["merchant_id", "checkout_id"],
        unique=True,
    )
    op.create_index(
        "uq_commerce_checkout_provider_id",
        "commerce_checkouts",
        ["provider", "provider_checkout_id"],
        unique=True,
    )
    op.create_index(
        "ix_commerce_checkout_order",
        "commerce_checkouts",
        ["merchant_id", "order_id", "created_at"],
        unique=False,
    )
    op.create_table(
        "commerce_provider_events",
        sa.Column("row_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("merchant_id", sa.String(length=128), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("event_id", sa.String(length=256), nullable=False),
        sa.Column("event_type", sa.String(length=128), nullable=False),
        sa.Column("order_id", sa.String(length=128), nullable=False),
        sa.Column("attempt_id", sa.String(length=128), nullable=False),
        sa.Column("payload_sha256", sa.String(length=64), nullable=False),
        sa.Column("event_json", sa.Text(), nullable=False),
        sa.Column("state", sa.String(length=32), nullable=False),
        sa.Column("retry_count", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.String(length=512), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("row_id"),
    )
    op.create_index(
        "uq_commerce_provider_event",
        "commerce_provider_events",
        ["provider", "event_id"],
        unique=True,
    )
    op.create_index(
        "ix_commerce_provider_event_recovery",
        "commerce_provider_events",
        ["state", "next_retry_at", "received_at"],
        unique=False,
    )
    op.create_index(
        "ix_commerce_provider_event_order",
        "commerce_provider_events",
        ["merchant_id", "order_id", "received_at"],
        unique=False,
    )


def downgrade() -> None:
    """Remove only the checkout fulfilment and provider-event tables."""

    op.drop_table("commerce_provider_events")
    op.drop_table("commerce_checkouts")
