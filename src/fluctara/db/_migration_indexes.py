# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Resumable Alembic index builds
"""Build simple migration indexes without blocking PostgreSQL table writers."""

from __future__ import annotations

from alembic import op
from sqlalchemy import text

# IF NOT EXISTS accepts even a failed concurrent build or a different index
# with the same name. Verify the expected ordinary btree keys before stamping.
_INDEX_READY = text(
    """
    SELECT i.indisvalid AND i.indisready AND i.indislive
       AND i.indisunique = :is_unique AND am.amname = 'btree'
       AND i.indpred IS NULL AND i.indexprs IS NULL
       AND i.indnatts = i.indnkeyatts
       AND ARRAY(
           SELECT a.attname::text
           FROM unnest(i.indkey, i.indclass, i.indcollation, i.indoption)
               WITH ORDINALITY AS k(attnum, opclass, coll, options, position)
           JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = k.attnum
           JOIN pg_opclass oc ON oc.oid = k.opclass
           WHERE oc.opcdefault AND k.coll = a.attcollation AND k.options = 0
           ORDER BY k.position
       ) = CAST(:columns AS text[])
       AND i.indnatts = cardinality(CAST(:columns AS text[]))
    FROM pg_index i
    JOIN pg_class c ON c.oid = i.indexrelid
    JOIN pg_am am ON am.oid = c.relam
    WHERE i.indrelid = to_regclass(:table_name) AND i.indexrelid = to_regclass(:index_name)
    """
)


def create_index(name: str, table: str, columns: list[str], *, unique: bool = False) -> None:
    """Resume a completed online build only when all keys and constraints match."""
    context = op.get_context()
    if context.dialect.name != "postgresql":
        op.create_index(name, table, columns, unique=unique)
        return
    with context.autocommit_block():
        op.create_index(
            name,
            table,
            columns,
            unique=unique,
            postgresql_concurrently=True,
            if_not_exists=not context.as_sql,
        )
    if context.as_sql:
        return
    ready = (
        op.get_bind()
        .execute(
            _INDEX_READY,
            {"index_name": name, "table_name": table, "columns": columns, "is_unique": unique},
        )
        .scalar_one_or_none()
    )
    if not ready:
        raise RuntimeError(
            f"Inspect invalid or mismatched index {name} before retrying the upgrade"
        )
