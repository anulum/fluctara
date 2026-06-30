# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — F6a7b8c9d0e1 Generic Store Unique Entity
"""Add the unique-entity index to generic_store.

The store previously had no uniqueness on ``(engine, entity_type, entity_id)``,
so a concurrent check-then-insert could leave duplicate rows. Collapse any
existing duplicates (keeping the newest) and add the unique index that the
upsert in PersistentEngineMixin._store now targets.

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-06-30
"""

from __future__ import annotations

from alembic import op

revision = "f6a7b8c9d0e1"
down_revision = "e5f6a7b8c9d0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Collapse duplicate entity rows, then create the unique index."""
    op.execute(
        "DELETE FROM generic_store WHERE id NOT IN ("
        "SELECT MAX(id) FROM generic_store "
        "GROUP BY engine, entity_type, entity_id)"
    )
    op.create_index(
        "uq_gs_entity",
        "generic_store",
        ["engine", "entity_type", "entity_id"],
        unique=True,
    )


def downgrade() -> None:
    """Drop the unique-entity index (duplicates are not restored)."""
    op.drop_index("uq_gs_entity", table_name="generic_store")
