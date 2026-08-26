# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Qualification ORM models
"""Qualification ORM models."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    DateTime,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from fluctara.db.orm.base import Base, _utcnow


class QualificationClaimRecord(Base):
    """Immutable version of one owner-scoped qualification claim."""

    __tablename__ = "qualification_claims"
    __table_args__ = (
        Index(
            "uq_qualification_owner_id_version",
            "owner_id",
            "qualification_id",
            "version",
            unique=True,
        ),
        Index("ix_qualification_owner_status", "owner_id", "status"),
        Index("ix_qualification_owner_target", "owner_id", "target_sha256"),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    qualification_id: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    target_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    claim_sha256: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    claim_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class QualificationAuditRecord(Base):
    """Append-only hash-chained operator event for qualification mutations."""

    __tablename__ = "qualification_audit_events"
    __table_args__ = (
        Index(
            "ix_qualification_audit_owner_claim",
            "owner_id",
            "qualification_id",
            "sequence",
        ),
    )

    sequence: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    qualification_id: Mapped[str] = mapped_column(String(128), nullable=False)
    claim_version: Mapped[int] = mapped_column(Integer, nullable=False)
    operator_id: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(32))
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(128), nullable=False)
    evidence_ids_json: Mapped[str] = mapped_column(Text, default="[]")
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    previous_event_sha256: Mapped[str | None] = mapped_column(String(64))
    event_sha256: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
