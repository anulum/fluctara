# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wide payment order migration
"""Give the order of payment messages the room that it needs.

The order is the time of a message in microseconds, which 32 bits cannot hold: PostgreSQL
refused to store the first payment. SQLite stores such numbers in either column.

Revision ID: e0f1a2b3c4d5
Revises: d9e0f1a2b3c4
Create Date: 2026-12-27
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e0f1a2b3c4d5"
down_revision = "d9e0f1a2b3c4"
branch_labels = None
depends_on = None


def _change(old: sa.Integer, new: sa.Integer) -> None:
    """Change the type of the column and keep its values."""
    with op.batch_alter_table("commerce_payment_attempts") as batch_op:
        batch_op.alter_column(
            "provider_sequence", existing_type=old, type_=new, existing_nullable=False
        )


def upgrade() -> None:
    """Store the order in 64 bits."""
    _change(sa.Integer(), sa.BigInteger())


def downgrade() -> None:
    """Go back to 32 bits; PostgreSQL refuses this once a payment has been stored."""
    _change(sa.BigInteger(), sa.Integer())
