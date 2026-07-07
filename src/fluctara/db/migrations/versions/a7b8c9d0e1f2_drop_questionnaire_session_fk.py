# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — A7b8c9d0e1f2 Drop Questionnaire Session Fk
"""Drop the spurious questionnaire_responses.session_id -> ent_sessions FK.

session_id on a questionnaire response is a soft correlation reference to the
client-supplied session identifier, not an ent_sessions foreign key. No route
ever populates ent_sessions (live sessions live in the raw ``sessions`` store),
so the foreign key could never be satisfied through the API and every submit
carrying a session_id raised ``sqlite3.IntegrityError`` -> HTTP 500. Rebuild the
table without that FK, keeping session_id as a plain indexed nullable column
(the same soft-reference convention used elsewhere, e.g. clinical adverse
events). The user_id -> users FK is retained: ``ensure_orm_user`` creates the
user row before every submit, so that constraint is satisfiable and meaningful.

SQLite cannot drop a foreign key in place, so the change goes through
``batch_alter_table`` (table recreate). A naming convention is supplied so the
otherwise-unnamed reflected FK can be addressed by ``drop_constraint``.

Revision ID: a7b8c9d0e1f2
Revises: f6a7b8c9d0e1
Create Date: 2026-07-07
"""

from __future__ import annotations

from alembic import op

revision = "a7b8c9d0e1f2"
down_revision = "f6a7b8c9d0e1"
branch_labels = None
depends_on = None

_NAMING = {
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
}


def upgrade() -> None:
    """Rebuild questionnaire_responses without the session_id -> ent_sessions FK."""
    with op.batch_alter_table("questionnaire_responses", naming_convention=_NAMING) as batch_op:
        batch_op.drop_constraint(
            "fk_questionnaire_responses_session_id_ent_sessions",
            type_="foreignkey",
        )


def downgrade() -> None:
    """Restore the session_id -> ent_sessions FK (ON DELETE SET NULL)."""
    with op.batch_alter_table("questionnaire_responses", naming_convention=_NAMING) as batch_op:
        batch_op.create_foreign_key(
            "fk_questionnaire_responses_session_id_ent_sessions",
            "ent_sessions",
            ["session_id"],
            ["id"],
            ondelete="SET NULL",
        )
