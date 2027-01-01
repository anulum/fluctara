# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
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

from fluctara.db._migration_indexes import create_index

revision = "f6a7b8c9d0e1"
down_revision = "e5f6a7b8c9d0"
branch_labels = None
depends_on = None


# Materialise the candidate pairs once, then release row locks at most every
# 1,000 removals. PostgreSQL keeps the read-only cursor across commits. Recheck
# both keys in each batch so a moved or vanished keeper cannot orphan a group.
# Materialise the keeper lookups first. Joining by the duplicated keys before
# filtering by id could produce every pair in the group.
_PRUNE_DUPLICATES = """
DO $prune$
DECLARE
    batch record;
BEGIN
    FOR batch IN
        WITH ranked AS (
            SELECT id, max(id) OVER (PARTITION BY engine, entity_type, entity_id) AS keeper
            FROM generic_store
        ), obsolete AS (
            SELECT id, keeper, (row_number() OVER (ORDER BY id) - 1) / 1000 AS part
            FROM ranked WHERE id <> keeper
        )
        SELECT array_agg(id ORDER BY id) AS old_ids, array_agg(keeper ORDER BY id) AS keep_ids
        FROM obsolete GROUP BY part ORDER BY part
    LOOP
        WITH retained AS MATERIALIZED (
            SELECT pair.old_id, fresh.engine, fresh.entity_type, fresh.entity_id
            FROM unnest(batch.old_ids, batch.keep_ids) AS pair(old_id, keep_id)
            JOIN generic_store AS fresh ON fresh.id = pair.keep_id
        )
        DELETE FROM generic_store AS stale USING retained
        WHERE stale.id = retained.old_id
          AND (stale.engine, stale.entity_type, stale.entity_id)
              = (retained.engine, retained.entity_type, retained.entity_id);
        COMMIT;
    END LOOP;
END
$prune$
"""


def upgrade() -> None:
    """Collapse duplicate entity rows, then create the unique index."""
    context = op.get_context()
    if context.dialect.name == "postgresql":
        with context.autocommit_block():
            op.execute(_PRUNE_DUPLICATES)
    else:
        op.execute(
            "DELETE FROM generic_store WHERE id NOT IN ("
            "SELECT MAX(id) FROM generic_store "
            "GROUP BY engine, entity_type, entity_id)"
        )
    create_index(
        "uq_gs_entity",
        "generic_store",
        ["engine", "entity_type", "entity_id"],
        unique=True,
    )


def downgrade() -> None:
    """Drop the unique-entity index (duplicates are not restored)."""
    op.drop_index("uq_gs_entity", table_name="generic_store")
