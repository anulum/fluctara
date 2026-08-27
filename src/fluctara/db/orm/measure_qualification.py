# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Measure Qualification ORM Models
"""Immutable measure-qualification pipeline revisions."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from fluctara.db.orm.base import Base, _utcnow


class MeasureQualificationRevisionRecord(Base):
    """One complete owner-scoped measure-qualification revision."""

    __tablename__ = "measure_qualification_revisions"
    __table_args__ = (
        Index(
            "uq_measure_qualification_owner_id_revision",
            "owner_id",
            "measure_qualification_id",
            "revision",
            unique=True,
        ),
        Index(
            "ix_measure_qualification_owner_base_claim",
            "owner_id",
            "qualification_id",
        ),
        Index(
            "ix_measure_qualification_owner_context",
            "owner_id",
            "context_of_use",
        ),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    measure_qualification_id: Mapped[str] = mapped_column(String(128), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    qualification_id: Mapped[str] = mapped_column(String(128), nullable=False)
    context_of_use: Mapped[str] = mapped_column(String(512), nullable=False)
    revision_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    revision_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
