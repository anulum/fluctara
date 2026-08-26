# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence-store ORM models
"""Evidence-store ORM models."""

from __future__ import annotations

import uuid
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


class EvidenceFrameKeyRecord(Base):
    """Stable idempotency key for one owner-scoped measurement frame."""

    __tablename__ = "evidence_frame_keys"
    __table_args__ = (
        Index(
            "uq_evidence_frame_owner_identity",
            "owner_id",
            "tenant_scope",
            "frame_id",
            unique=True,
        ),
        Index("ix_evidence_frame_key_received", "owner_id", "tenant_scope", "received_at"),
    )

    key_id: Mapped[str] = mapped_column(
        String(32), primary_key=True, default=lambda: uuid.uuid4().hex
    )
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    tenant_scope: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    frame_id: Mapped[str] = mapped_column(String(128), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    payload_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class EvidenceFrameRecord(Base):
    """Encrypted canonical frame payload indexed by operational receipt time."""

    __tablename__ = "evidence_frames"
    __table_args__ = (
        Index(
            "ix_evidence_frame_owner_stream_time",
            "owner_id",
            "tenant_scope",
            "stream_id",
            "received_at",
        ),
        Index("ix_evidence_frame_owner_type_time", "owner_id", "frame_type", "received_at"),
        Index("ix_evidence_frame_migration", "migration_id"),
    )

    row_id: Mapped[str] = mapped_column(
        String(32), primary_key=True, default=lambda: uuid.uuid4().hex
    )
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), primary_key=True, nullable=False
    )
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    tenant_scope: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    frame_id: Mapped[str] = mapped_column(String(128), nullable=False)
    stream_id: Mapped[str] = mapped_column(String(128), nullable=False)
    frame_type: Mapped[str] = mapped_column(String(16), nullable=False)
    source_id: Mapped[str] = mapped_column(String(128), nullable=False)
    privacy_class: Mapped[str] = mapped_column(String(32), nullable=False)
    time_role: Mapped[str] = mapped_column(String(32), nullable=False)
    time_origin: Mapped[str] = mapped_column(String(32), nullable=False)
    time_domain_id: Mapped[str] = mapped_column(String(128), nullable=False)
    time_epoch_id: Mapped[str] = mapped_column(String(128), nullable=False)
    time_ticks: Mapped[str] = mapped_column(String(20), nullable=False)
    payload_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    migration_id: Mapped[str | None] = mapped_column(String(128))


class EvidenceMigrationRecord(Base):
    """Durable no-loss receipt for one evidence-store cutover attempt."""

    __tablename__ = "evidence_migrations"

    migration_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    source_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    source_rows: Mapped[int] = mapped_column(Integer, nullable=False)
    imported_rows: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    source_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    target_sha256: Mapped[str | None] = mapped_column(String(64))
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    rolled_back_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
