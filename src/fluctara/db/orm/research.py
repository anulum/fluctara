# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research Contract ORM Models
"""Outcome-registry and self-tracking study persistence models."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from fluctara.db.orm.base import Base, _utcnow


class OutcomeRegistryRevisionRecord(Base):
    """Immutable owner-scoped outcome-registry revision."""

    __tablename__ = "outcome_registry_revisions"
    __table_args__ = (
        Index(
            "uq_outcome_registry_owner_id_revision",
            "owner_id",
            "registry_id",
            "revision",
            unique=True,
        ),
        Index("ix_outcome_registry_owner_context", "owner_id", "context_of_use"),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    registry_id: Mapped[str] = mapped_column(String(128), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    context_of_use: Mapped[str] = mapped_column(String(256), nullable=False)
    registry_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    registry_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class SelfTrackingStudyRecord(Base):
    """One owner-scoped immutable protocol with a narrow mutable lifecycle."""

    __tablename__ = "self_tracking_studies"
    __table_args__ = (
        Index("uq_self_tracking_owner_id", "owner_id", "study_id", unique=True),
        Index("ix_self_tracking_owner_updated", "owner_id", "updated_at", "study_id"),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    study_id: Mapped[str] = mapped_column(String(128), nullable=False)
    protocol_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    protocol_json: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    stopped_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    #: Sealed allocation and nonce of a double-blind study; only its commitment is public.
    allocation_json: Mapped[str | None] = mapped_column(Text, nullable=True)


class SelfTrackingPeriodRecord(Base):
    """One frozen schedule row with at most one immutable observation."""

    __tablename__ = "self_tracking_periods"
    __table_args__ = (
        Index(
            "uq_self_tracking_period",
            "owner_id",
            "study_id",
            "period_index",
            unique=True,
        ),
        Index("ix_self_tracking_period_study", "owner_id", "study_id", "period_index"),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    study_id: Mapped[str] = mapped_column(String(128), nullable=False)
    period_index: Mapped[int] = mapped_column(Integer, nullable=False)
    phase: Mapped[str] = mapped_column(String(32), nullable=False)
    plan_json: Mapped[str] = mapped_column(Text, nullable=False)
    observation_json: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: Sealed playback receipt of a double-blind period; its observation needs one.
    playback_json: Mapped[str | None] = mapped_column(Text, nullable=True)


class SelfTrackingEventRecord(Base):
    """Append-only deviation, adverse-event, or stop record."""

    __tablename__ = "self_tracking_events"
    __table_args__ = (
        Index("uq_self_tracking_event_id", "event_id", unique=True),
        Index("ix_self_tracking_event_study", "owner_id", "study_id", "occurred_at"),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    study_id: Mapped[str] = mapped_column(String(128), nullable=False)
    event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    event_json: Mapped[str] = mapped_column(Text, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
