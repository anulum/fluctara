# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Durable integration service identity migration
"""Create hash-only, tenant-bound service principals and admission state."""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d1e2f3a4b5c6"
down_revision = "c0d1e2f3a4b5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Create the service-key authority without storing recoverable credentials."""
    op.create_table(
        "integration_service_keys",
        sa.Column("key_id", sa.String(32), primary_key=True),
        sa.Column("tenant_id", sa.String(64), nullable=False),
        sa.Column("issuing_owner_id", sa.String(128), nullable=False),
        sa.Column("label", sa.String(80), nullable=False),
        sa.Column("secret_sha256", sa.String(64), nullable=False),
        sa.Column("scopes_json", sa.Text(), nullable=False),
        sa.Column("rate_limit_per_minute", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("window_epoch_minute", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("window_count", sa.Integer(), nullable=False, server_default="0"),
        sa.CheckConstraint(
            "rate_limit_per_minute BETWEEN 1 AND 120", name="ck_integration_key_rate"
        ),
        sa.CheckConstraint("window_count >= 0", name="ck_integration_key_window_count"),
    )
    op.create_index(
        "ix_integration_service_keys_tenant_id", "integration_service_keys", ["tenant_id"]
    )


def downgrade() -> None:
    """Refuse deletion of issued service identities and revocation evidence."""
    raise RuntimeError(
        "Integration service-key schema downgrade is disabled; retain the table "
        "and disable service-key issuance for application rollback"
    )
