# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Purchase Payer Email Digest Migration
"""Separate immutable checkout email custody from the signed payer identity."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b0c1d2e3f4a5"
down_revision: str | None = "a9b0c1d2e3f4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the optional digest established by a signed provider event."""

    with op.batch_alter_table("commerce_purchase_access") as batch:
        batch.add_column(sa.Column("payer_email_digest", sa.String(length=64), nullable=True))
        batch.create_index(
            "ix_commerce_purchase_access_payer_email",
            ["merchant_id", "payer_email_digest", "created_at"],
            unique=False,
        )


def downgrade() -> None:
    """Remove signed-payer lookup custody without touching checkout identity."""

    with op.batch_alter_table("commerce_purchase_access") as batch:
        batch.drop_index("ix_commerce_purchase_access_payer_email")
        batch.drop_column("payer_email_digest")
