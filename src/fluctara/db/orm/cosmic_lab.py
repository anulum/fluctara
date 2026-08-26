# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Experimental Lab ORM models
"""Experimental Lab ORM models."""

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


class CosmicLabExplorationRecord(Base):
    """Stable owner-scoped identity for one private Experimental Lab artefact."""

    __tablename__ = "cosmic_lab_explorations"
    __table_args__ = (
        Index("uq_cosmic_lab_owner_id", "owner_id", "exploration_id", unique=True),
        Index("ix_cosmic_lab_owner_updated", "owner_id", "updated_at", "exploration_id"),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    exploration_id: Mapped[str] = mapped_column(String(128), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    current_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CosmicLabRevisionRecord(Base):
    """Immutable encrypted content for one Experimental Lab revision."""

    __tablename__ = "cosmic_lab_revisions"
    __table_args__ = (
        Index(
            "uq_cosmic_lab_revision",
            "owner_id",
            "exploration_id",
            "revision",
            unique=True,
        ),
        Index("uq_cosmic_lab_replay", "owner_id", "idempotency_key", unique=True),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    exploration_id: Mapped[str] = mapped_column(String(128), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    snapshot_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CosmicLabTombstoneRecord(Base):
    """Value-free replayable evidence of owner-requested Lab deletion."""

    __tablename__ = "cosmic_lab_tombstones"
    __table_args__ = (
        Index("uq_cosmic_lab_delete_replay", "owner_id", "idempotency_key", unique=True),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    exploration_id: Mapped[str] = mapped_column(String(128), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    deleted_revisions: Mapped[int] = mapped_column(Integer, nullable=False)
    final_content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    deleted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
