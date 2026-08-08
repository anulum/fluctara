# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — One-Time Commerce Migration
"""Add provider-independent orders, entitlements, grants, and audit history.

Revision ID: d0e1f2a3b4c5
Revises: c9d0e1f2a3b4
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "d0e1f2a3b4c5"
down_revision = "c9d0e1f2a3b4"
branch_labels = None
depends_on = None


def _identity_columns() -> tuple[sa.Column[Any], ...]:
    return (
        sa.Column[Any]("row_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column[Any]("merchant_id", sa.String(length=128), nullable=False),
    )


def _snapshot_columns() -> tuple[sa.Column[Any], ...]:
    return (
        sa.Column[Any]("snapshot_json", sa.Text(), nullable=False),
        sa.Column[Any]("revision", sa.Integer(), nullable=False),
        sa.Column[Any]("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column[Any]("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def upgrade() -> None:
    """Create one-time commerce state and immutable evidence tables."""

    op.create_table(
        "commerce_orders",
        *_identity_columns(),
        sa.Column("order_id", sa.String(length=128), nullable=False),
        sa.Column("customer_id", sa.String(length=128), nullable=True),
        sa.Column("claim_secret_sha256", sa.String(length=64), nullable=True),
        sa.Column("sku_id", sa.String(length=128), nullable=False),
        *_snapshot_columns(),
        sa.PrimaryKeyConstraint("row_id"),
    )
    op.create_index(
        "uq_commerce_order_merchant_id",
        "commerce_orders",
        ["merchant_id", "order_id"],
        unique=True,
    )
    op.create_index(
        "ix_commerce_order_customer",
        "commerce_orders",
        ["merchant_id", "customer_id", "created_at"],
        unique=False,
    )
    op.create_table(
        "commerce_payment_attempts",
        *_identity_columns(),
        sa.Column("attempt_id", sa.String(length=128), nullable=False),
        sa.Column("order_id", sa.String(length=128), nullable=False),
        *_snapshot_columns(),
        sa.Column("provider_sequence", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("row_id"),
    )
    op.create_index(
        "uq_commerce_attempt_merchant_id",
        "commerce_payment_attempts",
        ["merchant_id", "attempt_id"],
        unique=True,
    )
    op.create_index(
        "ix_commerce_attempt_order",
        "commerce_payment_attempts",
        ["merchant_id", "order_id", "created_at"],
        unique=False,
    )
    op.create_table(
        "commerce_entitlements",
        *_identity_columns(),
        sa.Column("entitlement_id", sa.String(length=128), nullable=False),
        sa.Column("order_id", sa.String(length=128), nullable=False),
        sa.Column("subject_user_id", sa.String(length=128), nullable=True),
        *_snapshot_columns(),
        sa.PrimaryKeyConstraint("row_id"),
        sa.UniqueConstraint("entitlement_id"),
    )
    op.create_index(
        "uq_commerce_entitlement_order",
        "commerce_entitlements",
        ["merchant_id", "order_id"],
        unique=True,
    )
    op.create_index(
        "ix_commerce_entitlement_subject",
        "commerce_entitlements",
        ["merchant_id", "subject_user_id"],
        unique=False,
    )
    op.create_table(
        "commerce_download_grants",
        *_identity_columns(),
        sa.Column("grant_id", sa.String(length=128), nullable=False),
        sa.Column("entitlement_id", sa.String(length=128), nullable=False),
        sa.Column("subject_user_id", sa.String(length=128), nullable=False),
        sa.Column("secret_sha256", sa.String(length=64), nullable=False),
        *_snapshot_columns(),
        sa.PrimaryKeyConstraint("row_id"),
    )
    op.create_index(
        "uq_commerce_grant_merchant_id",
        "commerce_download_grants",
        ["merchant_id", "grant_id"],
        unique=True,
    )
    op.create_index(
        "uq_commerce_grant_secret",
        "commerce_download_grants",
        ["secret_sha256"],
        unique=True,
    )
    op.create_index(
        "ix_commerce_grant_entitlement",
        "commerce_download_grants",
        ["merchant_id", "entitlement_id"],
        unique=False,
    )
    op.create_table(
        "commerce_events",
        sa.Column("sequence", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("event_id", sa.String(length=128), nullable=False),
        sa.Column("merchant_id", sa.String(length=128), nullable=False),
        sa.Column("actor_id", sa.String(length=128), nullable=False),
        sa.Column("action", sa.String(length=128), nullable=False),
        sa.Column("order_id", sa.String(length=128), nullable=False),
        sa.Column("reason_code", sa.String(length=128), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("previous_event_sha256", sa.String(length=64), nullable=True),
        sa.Column("event_sha256", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("sequence"),
        sa.UniqueConstraint("event_sha256"),
    )
    op.create_index(
        "uq_commerce_event_merchant_id",
        "commerce_events",
        ["merchant_id", "event_id"],
        unique=True,
    )
    op.create_index(
        "ix_commerce_event_order",
        "commerce_events",
        ["merchant_id", "order_id", "sequence"],
        unique=False,
    )
    op.create_table(
        "commerce_replays",
        *_identity_columns(),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("action", sa.String(length=128), nullable=False),
        sa.Column("request_sha256", sa.String(length=64), nullable=False),
        sa.Column("response_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("row_id"),
    )
    op.create_index(
        "uq_commerce_replay_merchant_key",
        "commerce_replays",
        ["merchant_id", "idempotency_key"],
        unique=True,
    )


def downgrade() -> None:
    """Remove only the one-time commerce tables."""

    for table in (
        "commerce_replays",
        "commerce_events",
        "commerce_download_grants",
        "commerce_entitlements",
        "commerce_payment_attempts",
        "commerce_orders",
    ):
        op.drop_table(table)
