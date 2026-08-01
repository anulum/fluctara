# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Programme Catalogue Migration
"""Add stable programmes and append-only catalogue history.

Revision ID: c9d0e1f2a3b4
Revises: b8c9d0e1f2a3
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c9d0e1f2a3b4"
down_revision = "b8c9d0e1f2a3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create normalized programme catalogue and replay tables."""

    op.create_table(
        "programmes",
        sa.Column("row_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("programme_id", sa.String(length=128), nullable=False),
        sa.Column("slug", sa.String(length=96), nullable=False),
        sa.Column("title", sa.String(length=256), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("row_id"),
    )
    op.create_index(
        "uq_programme_owner_id",
        "programmes",
        ["owner_id", "programme_id"],
        unique=True,
    )
    op.create_index(
        "uq_programme_owner_slug",
        "programmes",
        ["owner_id", "slug"],
        unique=True,
    )
    op.create_table(
        "programme_versions",
        sa.Column("row_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("programme_id", sa.String(length=128), nullable=False),
        sa.Column("version", sa.String(length=128), nullable=False),
        sa.Column("content_sha256", sa.String(length=64), nullable=False),
        sa.Column("content_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("row_id"),
    )
    op.create_index(
        "uq_programme_version_owner_identity",
        "programme_versions",
        ["owner_id", "programme_id", "version"],
        unique=True,
    )
    op.create_index(
        "uq_programme_version_content",
        "programme_versions",
        ["owner_id", "content_sha256"],
        unique=True,
    )
    op.create_table(
        "programme_version_states",
        sa.Column("row_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("programme_id", sa.String(length=128), nullable=False),
        sa.Column("version", sa.String(length=128), nullable=False),
        sa.Column("state_revision", sa.Integer(), nullable=False),
        sa.Column("lifecycle", sa.String(length=32), nullable=False),
        sa.Column("superseded_by_version", sa.String(length=128), nullable=True),
        sa.Column("reason", sa.String(length=512), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("row_id"),
    )
    op.create_index(
        "uq_programme_version_state_revision",
        "programme_version_states",
        ["owner_id", "programme_id", "version", "state_revision"],
        unique=True,
    )
    op.create_table(
        "programme_assets",
        sa.Column("row_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("asset_id", sa.String(length=128), nullable=False),
        sa.Column("programme_id", sa.String(length=128), nullable=False),
        sa.Column("version", sa.String(length=128), nullable=False),
        sa.Column("asset_json", sa.Text(), nullable=False),
        sa.Column("artifact_sha256", sa.String(length=64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("row_id"),
    )
    op.create_index(
        "uq_programme_asset_owner_id",
        "programme_assets",
        ["owner_id", "asset_id"],
        unique=True,
    )
    op.create_index(
        "uq_programme_asset_owner_digest",
        "programme_assets",
        ["owner_id", "artifact_sha256"],
        unique=True,
    )
    op.create_index(
        "ix_programme_asset_version",
        "programme_assets",
        ["owner_id", "programme_id", "version"],
        unique=False,
    )
    op.create_table(
        "programme_skus",
        sa.Column("row_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("sku_id", sa.String(length=128), nullable=False),
        sa.Column("programme_id", sa.String(length=128), nullable=False),
        sa.Column("version", sa.String(length=128), nullable=False),
        sa.Column("sku_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("row_id"),
    )
    op.create_index(
        "uq_programme_sku_owner_id",
        "programme_skus",
        ["owner_id", "sku_id"],
        unique=True,
    )
    op.create_index(
        "ix_programme_sku_version",
        "programme_skus",
        ["owner_id", "programme_id", "version"],
        unique=False,
    )
    op.create_table(
        "programme_collections",
        sa.Column("row_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("collection_id", sa.String(length=128), nullable=False),
        sa.Column("slug", sa.String(length=96), nullable=False),
        sa.Column("title", sa.String(length=256), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("row_id"),
    )
    op.create_index(
        "uq_programme_collection_owner_id",
        "programme_collections",
        ["owner_id", "collection_id"],
        unique=True,
    )
    op.create_index(
        "uq_programme_collection_owner_slug",
        "programme_collections",
        ["owner_id", "slug"],
        unique=True,
    )
    op.create_table(
        "programme_collection_revisions",
        sa.Column("row_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("collection_id", sa.String(length=128), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("members_sha256", sa.String(length=64), nullable=False),
        sa.Column("members_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("row_id"),
    )
    op.create_index(
        "uq_programme_collection_revision",
        "programme_collection_revisions",
        ["owner_id", "collection_id", "revision"],
        unique=True,
    )
    op.create_table(
        "programme_audit_events",
        sa.Column("sequence", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("event_id", sa.String(length=128), nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("operator_id", sa.String(length=128), nullable=False),
        sa.Column("action", sa.String(length=128), nullable=False),
        sa.Column("entity_kind", sa.String(length=128), nullable=False),
        sa.Column("entity_id", sa.String(length=128), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("resulting_revision", sa.Integer(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("previous_event_sha256", sa.String(length=64), nullable=True),
        sa.Column("event_sha256", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("sequence"),
        sa.UniqueConstraint("event_id"),
        sa.UniqueConstraint("event_sha256"),
    )
    op.create_index(
        "ix_programme_audit_owner_sequence",
        "programme_audit_events",
        ["owner_id", "sequence"],
        unique=False,
    )
    op.create_table(
        "programme_idempotency",
        sa.Column("row_id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("owner_id", sa.String(length=128), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("action", sa.String(length=128), nullable=False),
        sa.Column("request_sha256", sa.String(length=64), nullable=False),
        sa.Column("response_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("row_id"),
    )
    op.create_index(
        "uq_programme_idempotency_owner_key",
        "programme_idempotency",
        ["owner_id", "idempotency_key"],
        unique=True,
    )


def downgrade() -> None:
    """Remove only programme catalogue tables."""

    for table in (
        "programme_idempotency",
        "programme_audit_events",
        "programme_collection_revisions",
        "programme_collections",
        "programme_skus",
        "programme_assets",
        "programme_version_states",
        "programme_versions",
        "programmes",
    ):
        op.drop_table(table)
