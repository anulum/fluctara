# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Withdrawal table migration
"""Add the table of statements by which consumers withdraw from a contract.

Revision ID: d9e0f1a2b3c4
Revises: c8d9e0f1a2b3
Create Date: 2026-12-26
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d9e0f1a2b3c4"
down_revision = "c8d9e0f1a2b3"
branch_labels = None
depends_on = None

_TABLE = "commerce_withdrawals"


def _present() -> bool:
    """Return whether the application already created the table."""
    return sa.inspect(op.get_bind()).has_table(_TABLE)


def upgrade() -> None:
    """Create the table with its indexes unless it exists."""
    if _present():
        return
    op.create_table(
        _TABLE,
        sa.Column("row_id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("merchant_id", sa.String(128), nullable=False),
        sa.Column("statement_id", sa.String(32), nullable=False),
        sa.Column("email_digest", sa.String(64), nullable=False),
        sa.Column("statement_digest", sa.String(64), nullable=False),
        sa.Column("statement_ciphertext", sa.Text(), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "uq_commerce_withdrawal_id", _TABLE, ["merchant_id", "statement_id"], unique=True
    )
    op.create_index(
        "ix_commerce_withdrawal_email", _TABLE, ["merchant_id", "email_digest", "received_at"]
    )


def downgrade() -> None:
    """Drop the table and its indexes."""
    if _present():
        op.drop_table(_TABLE)
