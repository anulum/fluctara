# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Passwordless Purchase Asset Sets Migration
"""Normalize one immutable purchased asset set per passwordless purchase."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a9b0c1d2e3f4"
down_revision = "f8a9b0c1d2e3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Backfill singular purchases, then make the normalized set authoritative."""

    op.create_table(
        "commerce_purchase_assets",
        sa.Column("row_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("merchant_id", sa.String(length=128), nullable=False),
        sa.Column("purchase_id", sa.String(length=128), nullable=False),
        sa.Column("asset_id", sa.String(length=128), nullable=False),
        sa.Column("asset_sha256", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("row_id"),
    )
    op.create_index(
        "uq_commerce_purchase_asset",
        "commerce_purchase_assets",
        ["merchant_id", "purchase_id", "asset_id"],
        unique=True,
    )
    op.create_index(
        "ix_commerce_purchase_asset_purchase",
        "commerce_purchase_assets",
        ["merchant_id", "purchase_id"],
        unique=False,
    )
    op.execute(
        sa.text(
            "INSERT INTO commerce_purchase_assets "
            "(merchant_id, purchase_id, asset_id, asset_sha256, created_at) "
            "SELECT merchant_id, purchase_id, asset_id, asset_sha256, created_at "
            "FROM commerce_purchase_access"
        )
    )
    with op.batch_alter_table("commerce_purchase_access") as batch:
        batch.drop_column("asset_sha256")
        batch.drop_column("asset_id")


def downgrade() -> None:
    """Restore one deterministic member per legacy purchase before dropping the set."""

    with op.batch_alter_table("commerce_purchase_access") as batch:
        batch.add_column(sa.Column("asset_id", sa.String(length=128), nullable=True))
        batch.add_column(sa.Column("asset_sha256", sa.String(length=64), nullable=True))
    op.execute(
        sa.text(
            "UPDATE commerce_purchase_access SET "
            "asset_id = (SELECT asset_id FROM commerce_purchase_assets a "
            "WHERE a.merchant_id = commerce_purchase_access.merchant_id "
            "AND a.purchase_id = commerce_purchase_access.purchase_id "
            "ORDER BY asset_id LIMIT 1), "
            "asset_sha256 = (SELECT asset_sha256 FROM commerce_purchase_assets a "
            "WHERE a.merchant_id = commerce_purchase_access.merchant_id "
            "AND a.purchase_id = commerce_purchase_access.purchase_id "
            "ORDER BY asset_id LIMIT 1)"
        )
    )
    with op.batch_alter_table("commerce_purchase_access") as batch:
        batch.alter_column("asset_id", nullable=False)
        batch.alter_column("asset_sha256", nullable=False)
    op.drop_index(
        "ix_commerce_purchase_asset_purchase",
        table_name="commerce_purchase_assets",
    )
    op.drop_index("uq_commerce_purchase_asset", table_name="commerce_purchase_assets")
    op.drop_table("commerce_purchase_assets")
