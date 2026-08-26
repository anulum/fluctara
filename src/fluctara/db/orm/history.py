# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session-history ORM models
"""Session-history ORM models."""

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

from fluctara.db.orm.base import Base


class SessionHistoryRecord(Base):
    """Encrypted original compile snapshot or value-free deletion tombstone."""

    __tablename__ = "session_history_records"
    __table_args__ = (
        Index("uq_session_history_owner_id", "owner_id", "history_id", unique=True),
        Index(
            "uq_session_history_owner_replay",
            "owner_id",
            "idempotency_key",
            unique=True,
        ),
        Index("ix_session_history_owner_created", "owner_id", "created_at", "history_id"),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    history_id: Mapped[str] = mapped_column(String(128), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    snapshot_ciphertext: Mapped[str | None] = mapped_column(Text)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SessionHistoryAnnotationRecord(Base):
    """Encrypted append-only observation erased with its owner history."""

    __tablename__ = "session_history_annotations"
    __table_args__ = (
        Index("uq_session_history_annotation_id", "annotation_id", unique=True),
        Index(
            "uq_session_history_annotation_replay",
            "owner_id",
            "idempotency_key",
            unique=True,
        ),
        Index("ix_session_history_annotation_owner", "owner_id", "history_id", "created_at"),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    annotation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    history_id: Mapped[str] = mapped_column(String(128), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    content_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    correction_of: Mapped[str | None] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class SessionHistorySyncRecord(Base):
    """Persistent exact acknowledgement for one offline mutation identity."""

    __tablename__ = "session_history_sync_operations"
    __table_args__ = (
        Index(
            "uq_session_history_sync_replay",
            "owner_id",
            "device_id",
            "operation_id",
            unique=True,
        ),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    device_id: Mapped[str] = mapped_column(String(128), nullable=False)
    operation_id: Mapped[str] = mapped_column(String(128), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    response_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
