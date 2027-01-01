# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — D4e5f6a7b8c9 Add Performance Indexes
"""Add performance indexes on protocol_id, device_type, instrument.

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-03-29
"""

from __future__ import annotations

from alembic import op

from fluctara.db._migration_indexes import create_index

revision = "d4e5f6a7b8c9"
down_revision = "c3d4e5f6a7b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Index protocol, device type and clinical instrument lookups."""
    create_index("ix_ent_sessions_protocol", "ent_sessions", ["protocol_id"])
    create_index("ix_biometric_device_type", "biometric_records", ["device_type"])
    create_index("ix_clinical_instrument", "clinical_outcomes", ["instrument"])


def downgrade() -> None:
    """Drop the protocol, device type and clinical instrument indexes."""
    op.drop_index("ix_clinical_instrument", "clinical_outcomes")
    op.drop_index("ix_biometric_device_type", "biometric_records")
    op.drop_index("ix_ent_sessions_protocol", "ent_sessions")
