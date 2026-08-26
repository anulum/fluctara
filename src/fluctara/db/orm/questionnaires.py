# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Questionnaire ORM models
"""Questionnaire ORM models."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from fluctara.db.orm.base import Base, _gen_id, _utcnow


class QuestionnaireResponseRecord(Base):
    """Persisted questionnaire response (pre/post session assessments)."""

    __tablename__ = "questionnaire_responses"
    __table_args__ = (
        Index("ix_qr_session", "session_id"),
        Index("ix_qr_user_ts", "user_id", "submitted_at"),
    )

    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=_gen_id)
    template_id: Mapped[str] = mapped_column(String(64), nullable=False)
    # session_id is a soft correlation reference to the client-supplied session
    # identifier, not an ent_sessions foreign key. No route populates ent_sessions
    # (live sessions live in the raw `sessions` store), so an FK here could never be
    # satisfied through the API and only ever raised IntegrityError on submit. Kept
    # as a plain indexed nullable column, matching the session_id convention used
    # elsewhere for soft references (e.g. clinical adverse_events).
    session_id: Mapped[str | None] = mapped_column(String(16))
    user_id: Mapped[str | None] = mapped_column(
        String(16), ForeignKey("users.id", ondelete="SET NULL")
    )
    timing: Mapped[str] = mapped_column(String(8), nullable=False)
    responses_json: Mapped[str] = mapped_column(Text, default="{}")
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
