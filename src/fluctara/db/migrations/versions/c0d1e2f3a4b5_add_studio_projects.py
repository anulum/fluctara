# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Saved Studio project schema migration
"""Add Studio project custody; refuse destructive downgrade of retained projects."""

import sqlalchemy as sa
from alembic import op

revision = "c0d1e2f3a4b5"
down_revision = "b0c1d2e3f4a5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create owner roots and independently versioned encrypted revision rows."""
    op.create_table(
        "studio_projects",
        sa.Column("owner_id", sa.String(128), primary_key=True),
        sa.Column("project_id", sa.String(128), primary_key=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deletion_key", sa.String(128), nullable=True),
        sa.Column("current_revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("current_revision >= 1", name="ck_studio_head_positive"),
    )
    op.create_table(
        "studio_revisions",
        sa.Column("owner_id", sa.String(128), primary_key=True),
        sa.Column("project_id", sa.String(128), primary_key=True),
        sa.Column("revision", sa.Integer(), primary_key=True),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("request_sha256", sa.String(64), nullable=False),
        sa.Column("content_sha256", sa.String(64), nullable=False),
        sa.Column("content_ciphertext", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["owner_id", "project_id"], ["studio_projects.owner_id", "studio_projects.project_id"]
        ),
        sa.UniqueConstraint("owner_id", "idempotency_key", name="uq_studio_revision_replay"),
        sa.CheckConstraint("revision >= 1", name="ck_studio_revision_positive"),
    )


def downgrade() -> None:
    """Retain schema for application rollback, including empty or concurrently written tables."""
    raise RuntimeError(
        "Studio schema downgrade is disabled; retain schema and disable Studio writes "
        "for application rollback"
    )
