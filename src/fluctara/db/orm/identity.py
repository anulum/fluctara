# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Identity and session ORM models
"""Identity and session ORM models."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from fluctara.db.orm.base import Base, _gen_id, _utcnow


class User(Base):
    """Authenticated user identity and account state."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=_gen_id)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    profile: Mapped[Profile | None] = relationship(
        back_populates="user", uselist=False, passive_deletes=True, cascade="all, delete-orphan"
    )
    sessions: Mapped[list[EntSession]] = relationship(back_populates="user", passive_deletes=True)
    presets: Mapped[list[Preset]] = relationship(
        back_populates="user", passive_deletes=True, cascade="all, delete-orphan"
    )


class Profile(Base):
    """User-owned personalisation and safety profile."""

    __tablename__ = "profiles"

    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=_gen_id)
    user_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False
    )
    birth_date: Mapped[str | None] = mapped_column(String(10))
    birth_time: Mapped[str | None] = mapped_column(String(8))
    birth_lat: Mapped[float | None] = mapped_column(Float)
    birth_lon: Mapped[float | None] = mapped_column(Float)
    iaf_hz: Mapped[float | None] = mapped_column(Float)
    chronotype: Mapped[str | None] = mapped_column(String(32))
    dosha: Mapped[str | None] = mapped_column(String(32))
    experience_level: Mapped[str | None] = mapped_column(String(32))
    sound_sensitivity: Mapped[float | None] = mapped_column(Float)
    has_epilepsy: Mapped[bool] = mapped_column(Boolean, default=False)
    has_pacemaker: Mapped[bool] = mapped_column(Boolean, default=False)
    has_heart_condition: Mapped[bool] = mapped_column(Boolean, default=False)
    is_pregnant: Mapped[bool] = mapped_column(Boolean, default=False)
    has_psychiatric_condition: Mapped[bool] = mapped_column(Boolean, default=False)
    goals_json: Mapped[str | None] = mapped_column(Text)
    onboarding_completed: Mapped[bool] = mapped_column(Boolean, default=False)
    preferences: Mapped[dict[str, Any] | None] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    user: Mapped[User] = relationship(back_populates="profile")


class EntSession(Base):
    """Entrainment session record."""

    __tablename__ = "ent_sessions"
    __table_args__ = (
        Index("ix_ent_sessions_user_created", "user_id", "created_at"),
        Index("ix_ent_sessions_protocol", "protocol_id"),
    )

    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=_gen_id)
    user_id: Mapped[str | None] = mapped_column(
        String(16), ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
    protocol_id: Mapped[str | None] = mapped_column(String(64))
    duration_s: Mapped[float] = mapped_column(Float, default=0.0)
    evs_grade: Mapped[str | None] = mapped_column(String(2))
    evs_avg: Mapped[float | None] = mapped_column(Float)
    evs_peak: Mapped[float | None] = mapped_column(Float)
    state_json: Mapped[str] = mapped_column(Text, default="{}")

    user: Mapped[User | None] = relationship(back_populates="sessions")
    biometrics: Mapped[list[BiometricRecord]] = relationship(back_populates="session")


class Preset(Base):
    """Reusable entrainment configuration owned by one user."""

    __tablename__ = "presets"

    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=_gen_id)
    user_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    protocol_id: Mapped[str | None] = mapped_column(String(64))
    carrier_hz: Mapped[float | None] = mapped_column(Float)
    beat_hz: Mapped[float | None] = mapped_column(Float)
    noise_type: Mapped[str | None] = mapped_column(String(32))
    noise_amp: Mapped[float | None] = mapped_column(Float)
    params_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    user: Mapped[User] = relationship(back_populates="presets")


class BiometricRecord(Base):
    """Timestamped biometric observation attached to an entrainment session."""

    __tablename__ = "biometric_records"
    __table_args__ = (
        Index("ix_biometric_session_ts", "session_id", "timestamp"),
        Index("ix_biometric_device_type", "device_type"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("ent_sessions.id", ondelete="CASCADE"), nullable=False
    )
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    device_type: Mapped[str | None] = mapped_column(String(32))
    heart_rate: Mapped[float | None] = mapped_column(Float)
    hrv_rmssd: Mapped[float | None] = mapped_column(Float)
    eeg_alpha: Mapped[float | None] = mapped_column(Float)
    eeg_beta: Mapped[float | None] = mapped_column(Float)
    eeg_theta: Mapped[float | None] = mapped_column(Float)
    eeg_delta: Mapped[float | None] = mapped_column(Float)
    eeg_gamma: Mapped[float | None] = mapped_column(Float)
    evs_score: Mapped[float | None] = mapped_column(Float)
    raw_json: Mapped[str | None] = mapped_column(Text)

    session: Mapped[EntSession] = relationship(back_populates="biometrics")


class ClinicalOutcome(Base):
    """Instrument score recorded for one user and optional session."""

    __tablename__ = "clinical_outcomes"
    __table_args__ = (
        Index("ix_clinical_user_created", "user_id", "created_at"),
        Index("ix_clinical_instrument", "instrument"),
    )

    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=_gen_id)
    user_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    session_id: Mapped[str | None] = mapped_column(
        String(16), ForeignKey("ent_sessions.id", ondelete="SET NULL")
    )
    instrument: Mapped[str] = mapped_column(String(32), nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    severity: Mapped[str | None] = mapped_column(String(32))
    responses_json: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
