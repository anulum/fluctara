# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Organisation and research ORM models
"""Organisation and research ORM models."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from fluctara.db.orm.base import Base, _gen_id, _utcnow


class Tenant(Base):
    """Organisation account and commercial plan state."""

    __tablename__ = "tenants"

    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=_gen_id)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    plan: Mapped[str] = mapped_column(String(32), default="free")
    branding_json: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class TenantMember(Base):
    """Role-bearing membership of a user in an organisation."""

    __tablename__ = "tenant_members"
    __table_args__ = (Index("ix_tenant_member", "tenant_id", "user_id", unique=True),)

    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=_gen_id)
    tenant_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(32), default="member")
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ResearchStudy(Base):
    """Research study identity, governance metadata and lifecycle state."""

    __tablename__ = "research_studies"

    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=_gen_id)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    pi_name: Mapped[str | None] = mapped_column(String(128))
    irb_number: Mapped[str | None] = mapped_column(String(64))
    phase: Mapped[str] = mapped_column(String(32), default="design")
    status: Mapped[str] = mapped_column(String(32), default="active")
    config_json: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class Report(Base):
    """Persisted user-facing report payload and format metadata."""

    __tablename__ = "reports"
    __table_args__ = (Index("ix_report_user_created", "user_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=_gen_id)
    user_id: Mapped[str | None] = mapped_column(
        String(16), ForeignKey("users.id", ondelete="SET NULL")
    )
    report_type: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    content_json: Mapped[str | None] = mapped_column(Text)
    format: Mapped[str] = mapped_column(String(16), default="json")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class GroupSession(Base):
    """Multi-participant entrainment session lifecycle record."""

    __tablename__ = "group_sessions"

    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=_gen_id)
    host_user_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    protocol_id: Mapped[str | None] = mapped_column(String(64))
    max_participants: Mapped[int] = mapped_column(Integer, default=10)
    status: Mapped[str] = mapped_column(String(16), default="waiting")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AnalyticsEvent(Base):
    """Timestamped analytics observation associated with one user."""

    __tablename__ = "analytics_events"
    __table_args__ = (Index("ix_analytics_user_ts", "user_id", "timestamp"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    value: Mapped[float | None] = mapped_column(Float)
    metadata_json: Mapped[str | None] = mapped_column(Text)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
