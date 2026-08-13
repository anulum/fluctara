# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session history migration
"""Add encrypted session history, annotations and offline sync receipts.

Revision ID: a4b5c6d7e8f9
Revises: f3b4c5d6e7f8
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a4b5c6d7e8f9"
down_revision = "f3b4c5d6e7f8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create private history, annotation and deterministic sync tables."""

    op.create_table(
        "session_history_records",
        sa.Column("row_id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("history_id", sa.String(128), nullable=False),
        sa.Column("owner_id", sa.String(128), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_sha256", sa.String(64), nullable=False),
        sa.Column("snapshot_ciphertext", sa.Text(), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "uq_session_history_owner_id",
        "session_history_records",
        ["owner_id", "history_id"],
        unique=True,
    )
    op.create_index(
        "uq_session_history_owner_replay",
        "session_history_records",
        ["owner_id", "idempotency_key"],
        unique=True,
    )
    op.create_index(
        "ix_session_history_owner_created",
        "session_history_records",
        ["owner_id", "created_at", "history_id"],
    )
    op.create_table(
        "session_history_annotations",
        sa.Column("row_id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("annotation_id", sa.String(128), nullable=False),
        sa.Column("history_id", sa.String(128), nullable=False),
        sa.Column("owner_id", sa.String(128), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_sha256", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(32), nullable=False),
        sa.Column("content_ciphertext", sa.Text(), nullable=False),
        sa.Column("correction_of", sa.String(128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "uq_session_history_annotation_id",
        "session_history_annotations",
        ["annotation_id"],
        unique=True,
    )
    op.create_index(
        "uq_session_history_annotation_replay",
        "session_history_annotations",
        ["owner_id", "idempotency_key"],
        unique=True,
    )
    op.create_index(
        "ix_session_history_annotation_owner",
        "session_history_annotations",
        ["owner_id", "history_id", "created_at"],
    )
    op.create_table(
        "session_history_sync_operations",
        sa.Column("row_id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("owner_id", sa.String(128), nullable=False),
        sa.Column("device_id", sa.String(128), nullable=False),
        sa.Column("operation_id", sa.String(128), nullable=False),
        sa.Column("request_sha256", sa.String(64), nullable=False),
        sa.Column("response_json", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "uq_session_history_sync_replay",
        "session_history_sync_operations",
        ["owner_id", "device_id", "operation_id"],
        unique=True,
    )


def downgrade() -> None:
    """Remove only session-history tables in dependency-safe order."""

    op.drop_table("session_history_sync_operations")
    op.drop_table("session_history_annotations")
    op.drop_table("session_history_records")
