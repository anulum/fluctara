# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — C3d4e5f6a7b8 Phase V Personalization
"""Phase V: add personalization columns to profiles + questionnaire_responses table.

Revision ID: c3d4e5f6a7b8
Revises: a1b2c3d4e5f6
Create Date: 2026-03-26
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c3d4e5f6a7b8"
down_revision = "a1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    """Add profile preferences and questionnaire response storage."""
    # Profile personalization columns
    op.add_column("profiles", sa.Column("dosha", sa.String(32), nullable=True))
    op.add_column("profiles", sa.Column("experience_level", sa.String(32), nullable=True))
    op.add_column("profiles", sa.Column("sound_sensitivity", sa.Float, nullable=True))
    op.add_column(
        "profiles", sa.Column("has_epilepsy", sa.Boolean, server_default="0", nullable=False)
    )
    op.add_column(
        "profiles", sa.Column("has_pacemaker", sa.Boolean, server_default="0", nullable=False)
    )
    op.add_column(
        "profiles",
        sa.Column("has_heart_condition", sa.Boolean, server_default="0", nullable=False),
    )
    op.add_column(
        "profiles", sa.Column("is_pregnant", sa.Boolean, server_default="0", nullable=False)
    )
    op.add_column(
        "profiles",
        sa.Column("has_psychiatric_condition", sa.Boolean, server_default="0", nullable=False),
    )
    op.add_column("profiles", sa.Column("goals_json", sa.Text, nullable=True))
    op.add_column(
        "profiles",
        sa.Column("onboarding_completed", sa.Boolean, server_default="0", nullable=False),
    )

    # Questionnaire responses table
    op.create_table(
        "questionnaire_responses",
        sa.Column("id", sa.String(16), primary_key=True),
        sa.Column("template_id", sa.String(64), nullable=False),
        sa.Column(
            "session_id",
            sa.String(16),
            sa.ForeignKey("ent_sessions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "user_id",
            sa.String(16),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("timing", sa.String(8), nullable=False),
        sa.Column("responses_json", sa.Text, server_default="{}"),
        sa.Column("submitted_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )
    op.create_index("ix_qr_session", "questionnaire_responses", ["session_id"])
    op.create_index("ix_qr_user_ts", "questionnaire_responses", ["user_id", "submitted_at"])


def downgrade() -> None:
    """Remove questionnaire responses and profile personalisation fields."""
    op.drop_index("ix_qr_user_ts", table_name="questionnaire_responses")
    op.drop_index("ix_qr_session", table_name="questionnaire_responses")
    op.drop_table("questionnaire_responses")

    op.drop_column("profiles", "onboarding_completed")
    op.drop_column("profiles", "goals_json")
    op.drop_column("profiles", "has_psychiatric_condition")
    op.drop_column("profiles", "is_pregnant")
    op.drop_column("profiles", "has_heart_condition")
    op.drop_column("profiles", "has_pacemaker")
    op.drop_column("profiles", "has_epilepsy")
    op.drop_column("profiles", "sound_sensitivity")
    op.drop_column("profiles", "experience_level")
    op.drop_column("profiles", "dosha")
