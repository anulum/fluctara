# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Double-blind personal study columns
"""Add the sealed allocation of a double-blind study and the playback receipt of a period.

Revision ID: b7c8d9e0f1a2
Revises: f9a0b1c2d3e4
Create Date: 2026-12-16
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "b7c8d9e0f1a2"
down_revision = "f9a0b1c2d3e4"
branch_labels = None
depends_on = None

_COLUMNS = (
    ("self_tracking_studies", "allocation_json"),
    ("self_tracking_periods", "playback_json"),
)


def _present(table: str) -> set[str]:
    """Return the column names ``table`` already has."""
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    """Add both nullable sealed text columns unless the application already created them.

    The application creates the tables its models register when it starts, so a table
    created after this change already carries its column.
    """
    for table, name in _COLUMNS:
        if name not in _present(table):
            column: sa.Column[Any] = sa.Column(name, sa.Text(), nullable=True)
            with op.batch_alter_table(table) as batch_op:
                batch_op.add_column(column)


def downgrade() -> None:
    """Drop both columns; open-label studies never use them."""
    for table, name in reversed(_COLUMNS):
        if name in _present(table):
            with op.batch_alter_table(table) as batch_op:
                batch_op.drop_column(name)
