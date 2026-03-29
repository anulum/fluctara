# Fluctara Engine
# License: GNU AGPL v3 | Commercial licensing available
"""Add performance indexes on protocol_id, device_type, instrument.

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-03-29
"""

from __future__ import annotations

from alembic import op

revision = "d4e5f6a7b8c9"
down_revision = "c3d4e5f6a7b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_ent_sessions_protocol", "ent_sessions", ["protocol_id"])
    op.create_index("ix_biometric_device_type", "biometric_records", ["device_type"])
    op.create_index("ix_clinical_instrument", "clinical_outcomes", ["instrument"])


def downgrade() -> None:
    op.drop_index("ix_clinical_instrument", "clinical_outcomes")
    op.drop_index("ix_biometric_device_type", "biometric_records")
    op.drop_index("ix_ent_sessions_protocol", "ent_sessions")
