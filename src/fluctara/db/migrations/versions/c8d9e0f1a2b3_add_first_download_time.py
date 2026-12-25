# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — First download of a purchased file
"""Add the time at which a purchased file was first downloaded.

Revision ID: c8d9e0f1a2b3
Revises: b7c8d9e0f1a2
Create Date: 2026-12-25
"""

from __future__ import annotations

from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "c8d9e0f1a2b3"
down_revision = "b7c8d9e0f1a2"
branch_labels = None
depends_on = None

_TABLE = "commerce_purchase_assets"
_COLUMN = "first_download_at"


def _present() -> bool:
    """Return whether the table already carries the column."""
    return _COLUMN in {column["name"] for column in sa.inspect(op.get_bind()).get_columns(_TABLE)}


def upgrade() -> None:
    """Add the nullable time unless the application already created it.

    A file downloaded before this change keeps an empty time: nothing recorded it.
    """
    if not _present():
        column: sa.Column[Any] = sa.Column(_COLUMN, sa.DateTime(timezone=True), nullable=True)
        with op.batch_alter_table(_TABLE) as batch_op:
            batch_op.add_column(column)


def downgrade() -> None:
    """Drop the time of the first download."""
    if _present():
        with op.batch_alter_table(_TABLE) as batch_op:
            batch_op.drop_column(_COLUMN)
