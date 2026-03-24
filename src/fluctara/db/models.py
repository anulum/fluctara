# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""SQLAlchemy ORM models for Fluctara."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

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
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _gen_id() -> str:
    return uuid.uuid4().hex[:16]


def _utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class User(Base):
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
    preferences: Mapped[dict | None] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    user: Mapped[User] = relationship(back_populates="profile")


class EntSession(Base):
    """Entrainment session record."""

    __tablename__ = "ent_sessions"
    __table_args__ = (Index("ix_ent_sessions_user_created", "user_id", "created_at"),)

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
    __tablename__ = "biometric_records"
    __table_args__ = (Index("ix_biometric_session_ts", "session_id", "timestamp"),)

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
    __tablename__ = "clinical_outcomes"
    __table_args__ = (Index("ix_clinical_user_created", "user_id", "created_at"),)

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
