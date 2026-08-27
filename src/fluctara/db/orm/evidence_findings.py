# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence Findings ORM Models
"""Relational heads and immutable revisions for owner-scoped findings."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from fluctara.db.orm.base import Base, _utcnow


class EvidenceFindingHeadRecord(Base):
    """Mutable authenticated pointer to one immutable finding history."""

    __tablename__ = "evidence_finding_heads"
    __table_args__ = (
        Index("uq_evidence_finding_owner_id", "owner_id", "finding_id", unique=True),
        Index(
            "uq_evidence_finding_owner_idempotency",
            "owner_id",
            "idempotency_key",
            unique=True,
        ),
        Index("ix_evidence_finding_owner_updated", "owner_id", "updated_at", "finding_id"),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    finding_id: Mapped[str] = mapped_column(String(128), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_digest: Mapped[str] = mapped_column(String(71), nullable=False)
    subject_ref: Mapped[str] = mapped_column(String(40), nullable=False)
    current_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    current_digest: Mapped[str] = mapped_column(String(71), nullable=False)
    current_revision_mac: Mapped[str] = mapped_column(String(64), nullable=False)
    head_mac: Mapped[str] = mapped_column(String(64), nullable=False)
    integrity_key_id: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class EvidenceFindingRevisionRecord(Base):
    """One append-only canonical evidence-finding revision row."""

    __tablename__ = "evidence_finding_revisions"
    __table_args__ = (
        Index(
            "uq_evidence_finding_revision",
            "owner_id",
            "finding_id",
            "revision",
            unique=True,
        ),
        Index("ix_evidence_finding_history", "owner_id", "finding_id", "revision"),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    finding_id: Mapped[str] = mapped_column(String(128), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    revision_json: Mapped[str] = mapped_column(Text, nullable=False)
    revision_digest: Mapped[str] = mapped_column(String(71), nullable=False)
    previous_digest: Mapped[str | None] = mapped_column(String(71), nullable=True)
    previous_mac: Mapped[str] = mapped_column(String(64), nullable=False)
    revision_mac: Mapped[str] = mapped_column(String(64), nullable=False)
    integrity_key_id: Mapped[str] = mapped_column(String(16), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
