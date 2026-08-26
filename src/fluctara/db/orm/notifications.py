# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Notification ORM models
"""Notification ORM models."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from fluctara.db.orm.base import Base, _gen_id, _utcnow


class Notification(Base):
    """Durable notification delivery and read-state record."""

    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notif_user_read", "user_id", "is_read"),)

    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=_gen_id)
    user_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    channel: Mapped[str] = mapped_column(String(32), default="in_app")
    template_id: Mapped[str] = mapped_column(String(128), default="")
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    body: Mapped[str | None] = mapped_column(Text)
    channels_json: Mapped[str] = mapped_column(Text, default='["in_app"]')
    priority: Mapped[str] = mapped_column(String(32), default="normal")
    status: Mapped[str] = mapped_column(String(32), default="delivered")
    category: Mapped[str] = mapped_column(String(64), default="system")
    metadata_json: Mapped[str] = mapped_column(Text, default="{}")
    is_read: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    dismissed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class NotificationPreference(Base):
    """Durable legacy notification preferences for one authenticated user."""

    __tablename__ = "notification_preferences"

    user_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    enabled_channels_json: Mapped[str] = mapped_column(Text, default='["in_app"]')
    digest_frequency: Mapped[str] = mapped_column(String(32), default="realtime")
    quiet_hours_start: Mapped[int | None] = mapped_column(Integer)
    quiet_hours_end: Mapped[int | None] = mapped_column(Integer)
    muted_categories_json: Mapped[str] = mapped_column(Text, default="[]")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


class NotificationRule(Base):
    """Durable legacy alert rule owned by one authenticated user."""

    __tablename__ = "notification_rules"
    __table_args__ = (Index("ix_notification_rules_user_active", "user_id", "active"),)

    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=_gen_id)
    user_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    conditions_json: Mapped[str] = mapped_column(Text, default="[]")
    template_id: Mapped[str] = mapped_column(String(128), nullable=False)
    channels_json: Mapped[str] = mapped_column(Text, default='["in_app","push"]')
    priority: Mapped[str] = mapped_column(String(32), default="high")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    cooldown_seconds: Mapped[int] = mapped_column(Integer, default=300)
    last_fired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class NotificationEscalationPolicy(Base):
    """Durable legacy escalation policy owned by one authenticated user."""

    __tablename__ = "notification_escalation_policies"
    __table_args__ = (Index("ix_notification_escalation_user_created", "user_id", "created_at"),)

    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=_gen_id)
    user_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    stages_json: Mapped[str] = mapped_column(Text, default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
