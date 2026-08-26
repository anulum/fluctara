# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Models
"""SQLAlchemy ORM models for Fluctara."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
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


# --- Batch 1 models: Privacy, Notifications, Tenants, Research, Reports ---


class ConsentRecord(Base):
    __tablename__ = "consent_records"

    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=_gen_id)
    user_id: Mapped[str] = mapped_column(
        String(16), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    purpose: Mapped[str] = mapped_column(String(64), nullable=False)
    granted: Mapped[bool] = mapped_column(Boolean, default=False)
    consent_text_hash: Mapped[str | None] = mapped_column(String(64))
    ip_address: Mapped[str | None] = mapped_column(String(45))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    withdrawn_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditEntry(Base):
    __tablename__ = "audit_entries"
    __table_args__ = (Index("ix_audit_user_ts", "user_id", "timestamp"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str | None] = mapped_column(String(16))
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    resource_type: Mapped[str | None] = mapped_column(String(64))
    resource_id: Mapped[str | None] = mapped_column(String(16))
    details_json: Mapped[str | None] = mapped_column(Text)
    ip_address: Mapped[str | None] = mapped_column(String(45))
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class Notification(Base):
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


class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=_gen_id)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    slug: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    plan: Mapped[str] = mapped_column(String(32), default="free")
    branding_json: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class TenantMember(Base):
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


class GenericStore(Base):
    """Flexible key-value store for engines that don't need dedicated models.

    Stores JSON-serialized state keyed by (engine, entity_type, entity_id).
    Engines use PersistentEngineMixin to read/write through this table
    instead of in-memory dicts.
    """

    __tablename__ = "generic_store"
    __table_args__ = (
        Index("ix_gs_engine_type", "engine", "entity_type"),
        Index("ix_gs_user", "user_id"),
        # One row per logical entity — the target of the upsert in
        # PersistentEngineMixin._store and the guard against the
        # check-then-insert race that previously duplicated rows.
        Index("uq_gs_entity", "engine", "entity_type", "entity_id", unique=True),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    engine: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(128), nullable=False)
    user_id: Mapped[str | None] = mapped_column(String(16))
    data_json: Mapped[str] = mapped_column(Text, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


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


class ProgrammeRecord(Base):
    """Stable owner-scoped programme identity."""

    __tablename__ = "programmes"
    __table_args__ = (
        Index("uq_programme_owner_id", "owner_id", "programme_id", unique=True),
        Index("uq_programme_owner_slug", "owner_id", "slug", unique=True),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    programme_id: Mapped[str] = mapped_column(String(128), nullable=False)
    slug: Mapped[str] = mapped_column(String(96), nullable=False)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ProgrammeVersionRecord(Base):
    """Immutable content for one exact programme version."""

    __tablename__ = "programme_versions"
    __table_args__ = (
        Index(
            "uq_programme_version_owner_identity",
            "owner_id",
            "programme_id",
            "version",
            unique=True,
        ),
        Index("uq_programme_version_content", "owner_id", "content_sha256", unique=True),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    programme_id: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[str] = mapped_column(String(128), nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    content_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ProgrammeVersionStateRecord(Base):
    """Append-only lifecycle state for immutable version content."""

    __tablename__ = "programme_version_states"
    __table_args__ = (
        Index(
            "uq_programme_version_state_revision",
            "owner_id",
            "programme_id",
            "version",
            "state_revision",
            unique=True,
        ),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    programme_id: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[str] = mapped_column(String(128), nullable=False)
    state_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    lifecycle: Mapped[str] = mapped_column(String(32), nullable=False)
    superseded_by_version: Mapped[str | None] = mapped_column(String(128))
    reason: Mapped[str] = mapped_column(String(512), nullable=False)
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ProgrammeAssetRecord(Base):
    """Immutable digest-addressed programme asset."""

    __tablename__ = "programme_assets"
    __table_args__ = (
        Index("uq_programme_asset_owner_id", "owner_id", "asset_id", unique=True),
        Index(
            "uq_programme_asset_owner_digest",
            "owner_id",
            "artifact_sha256",
            unique=True,
        ),
        Index(
            "ix_programme_asset_version",
            "owner_id",
            "programme_id",
            "version",
        ),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    asset_id: Mapped[str] = mapped_column(String(128), nullable=False)
    programme_id: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[str] = mapped_column(String(128), nullable=False)
    asset_json: Mapped[str] = mapped_column(Text, nullable=False)
    artifact_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ProgrammeSkuRecord(Base):
    """Immutable local-only commercial metadata."""

    __tablename__ = "programme_skus"
    __table_args__ = (
        Index("uq_programme_sku_owner_id", "owner_id", "sku_id", unique=True),
        Index(
            "ix_programme_sku_version",
            "owner_id",
            "programme_id",
            "version",
        ),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    sku_id: Mapped[str] = mapped_column(String(128), nullable=False)
    programme_id: Mapped[str] = mapped_column(String(128), nullable=False)
    version: Mapped[str] = mapped_column(String(128), nullable=False)
    sku_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ProgrammeCollectionRecord(Base):
    """Stable owner-scoped collection identity."""

    __tablename__ = "programme_collections"
    __table_args__ = (
        Index("uq_programme_collection_owner_id", "owner_id", "collection_id", unique=True),
        Index("uq_programme_collection_owner_slug", "owner_id", "slug", unique=True),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    collection_id: Mapped[str] = mapped_column(String(128), nullable=False)
    slug: Mapped[str] = mapped_column(String(96), nullable=False)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ProgrammeCollectionRevisionRecord(Base):
    """Append-only ordered collection membership snapshot."""

    __tablename__ = "programme_collection_revisions"
    __table_args__ = (
        Index(
            "uq_programme_collection_revision",
            "owner_id",
            "collection_id",
            "revision",
            unique=True,
        ),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    collection_id: Mapped[str] = mapped_column(String(128), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    members_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    members_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ProgrammeAuditRecord(Base):
    """Append-only hash-chained catalogue mutation event."""

    __tablename__ = "programme_audit_events"
    __table_args__ = (Index("ix_programme_audit_owner_sequence", "owner_id", "sequence"),)

    sequence: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    operator_id: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    entity_kind: Mapped[str] = mapped_column(String(128), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(128), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    resulting_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    previous_event_sha256: Mapped[str | None] = mapped_column(String(64))
    event_sha256: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)


class ProgrammeIdempotencyRecord(Base):
    """Durable replay result for one owner-scoped mutation key."""

    __tablename__ = "programme_idempotency"
    __table_args__ = (
        Index(
            "uq_programme_idempotency_owner_key",
            "owner_id",
            "idempotency_key",
            unique=True,
        ),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    response_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class CommerceOrderRecord(Base):
    """Current one-time order snapshot with a digest-only claim secret."""

    __tablename__ = "commerce_orders"
    __table_args__ = (
        Index("uq_commerce_order_merchant_id", "merchant_id", "order_id", unique=True),
        Index("ix_commerce_order_customer", "merchant_id", "customer_id", "created_at"),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    merchant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    order_id: Mapped[str] = mapped_column(String(128), nullable=False)
    customer_id: Mapped[str | None] = mapped_column(String(128))
    claim_secret_sha256: Mapped[str | None] = mapped_column(String(64))
    sku_id: Mapped[str] = mapped_column(String(128), nullable=False)
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class CommercePaymentAttemptRecord(Base):
    """Current provider-independent payment-attempt snapshot."""

    __tablename__ = "commerce_payment_attempts"
    __table_args__ = (
        Index("uq_commerce_attempt_merchant_id", "merchant_id", "attempt_id", unique=True),
        Index("ix_commerce_attempt_order", "merchant_id", "order_id", "created_at"),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    merchant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    attempt_id: Mapped[str] = mapped_column(String(128), nullable=False)
    order_id: Mapped[str] = mapped_column(String(128), nullable=False)
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    provider_sequence: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class CommerceEntitlementRecord(Base):
    """Current one-time entitlement snapshot, independent of subscriptions."""

    __tablename__ = "commerce_entitlements"
    __table_args__ = (
        Index(
            "uq_commerce_entitlement_order",
            "merchant_id",
            "order_id",
            unique=True,
        ),
        Index("ix_commerce_entitlement_subject", "merchant_id", "subject_user_id"),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    merchant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    entitlement_id: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    order_id: Mapped[str] = mapped_column(String(128), nullable=False)
    subject_user_id: Mapped[str | None] = mapped_column(String(128))
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class CommerceDownloadGrantRecord(Base):
    """Digest-only bounded grant; no asset body or delivery URL is stored."""

    __tablename__ = "commerce_download_grants"
    __table_args__ = (
        Index("uq_commerce_grant_merchant_id", "merchant_id", "grant_id", unique=True),
        Index("uq_commerce_grant_secret", "secret_sha256", unique=True),
        Index("ix_commerce_grant_entitlement", "merchant_id", "entitlement_id"),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    merchant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    grant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    entitlement_id: Mapped[str] = mapped_column(String(128), nullable=False)
    subject_user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    secret_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class CommerceEventRecord(Base):
    """Append-only predecessor-linked commerce mutation event."""

    __tablename__ = "commerce_events"
    __table_args__ = (
        Index("uq_commerce_event_merchant_id", "merchant_id", "event_id", unique=True),
        Index("ix_commerce_event_order", "merchant_id", "order_id", "sequence"),
    )

    sequence: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(128), nullable=False)
    merchant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    actor_id: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    order_id: Mapped[str] = mapped_column(String(128), nullable=False)
    reason_code: Mapped[str] = mapped_column(String(128), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    previous_event_sha256: Mapped[str | None] = mapped_column(String(64))
    event_sha256: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)


class CommerceReplayRecord(Base):
    """Durable owner-scoped idempotency result without bearer secrets."""

    __tablename__ = "commerce_replays"
    __table_args__ = (
        Index(
            "uq_commerce_replay_merchant_key",
            "merchant_id",
            "idempotency_key",
            unique=True,
        ),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    merchant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    response_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class CommerceCheckoutRecord(Base):
    """Account-bound Polar sandbox checkout without credential material."""

    __tablename__ = "commerce_checkouts"
    __table_args__ = (
        Index("uq_commerce_checkout_merchant_id", "merchant_id", "checkout_id", unique=True),
        Index(
            "uq_commerce_checkout_provider_id",
            "provider",
            "provider_checkout_id",
            unique=True,
        ),
        Index("ix_commerce_checkout_order", "merchant_id", "order_id", "created_at"),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    merchant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    checkout_id: Mapped[str] = mapped_column(String(128), nullable=False)
    order_id: Mapped[str] = mapped_column(String(128), nullable=False)
    attempt_id: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    customer_id: Mapped[str] = mapped_column(String(128), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_checkout_id: Mapped[str] = mapped_column(String(256), nullable=False)
    provider_product_id: Mapped[str] = mapped_column(String(256), nullable=False)
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class CommerceProviderEventRecord(Base):
    """Signed-provider event journal with bounded retry/dead-letter state."""

    __tablename__ = "commerce_provider_events"
    __table_args__ = (
        Index("uq_commerce_provider_event", "provider", "event_id", unique=True),
        Index("ix_commerce_provider_event_recovery", "state", "next_retry_at", "received_at"),
        Index("ix_commerce_provider_event_order", "merchant_id", "order_id", "received_at"),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    merchant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    event_id: Mapped[str] = mapped_column(String(256), nullable=False)
    event_type: Mapped[str] = mapped_column(String(128), nullable=False)
    order_id: Mapped[str] = mapped_column(String(128), nullable=False)
    attempt_id: Mapped[str] = mapped_column(String(128), nullable=False)
    payload_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    event_json: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CommerceDeliveryRecord(Base):
    """Digest-bound resumable delivery ticket without bearer token material."""

    __tablename__ = "commerce_deliveries"
    __table_args__ = (
        Index("uq_commerce_delivery_merchant_id", "merchant_id", "delivery_id", unique=True),
        Index("uq_commerce_delivery_token", "token_sha256", unique=True),
        Index(
            "ix_commerce_delivery_subject",
            "merchant_id",
            "subject_user_id",
            "created_at",
        ),
        Index("ix_commerce_delivery_entitlement", "merchant_id", "entitlement_id"),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    merchant_id: Mapped[str] = mapped_column(String(128), nullable=False)
    delivery_id: Mapped[str] = mapped_column(String(128), nullable=False)
    entitlement_id: Mapped[str] = mapped_column(String(128), nullable=False)
    subject_user_id: Mapped[str] = mapped_column(String(128), nullable=False)
    asset_id: Mapped[str] = mapped_column(String(128), nullable=False)
    token_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    asset_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    request_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    snapshot_json: Mapped[str] = mapped_column(Text, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# --- Phase V: Questionnaire persistence ---


class QuestionnaireResponseRecord(Base):
    """Persisted questionnaire response (pre/post session assessments)."""

    __tablename__ = "questionnaire_responses"
    __table_args__ = (
        Index("ix_qr_session", "session_id"),
        Index("ix_qr_user_ts", "user_id", "submitted_at"),
    )

    id: Mapped[str] = mapped_column(String(16), primary_key=True, default=_gen_id)
    template_id: Mapped[str] = mapped_column(String(64), nullable=False)
    # session_id is a soft correlation reference to the client-supplied session
    # identifier, not an ent_sessions foreign key. No route populates ent_sessions
    # (live sessions live in the raw `sessions` store), so an FK here could never be
    # satisfied through the API and only ever raised IntegrityError on submit. Kept
    # as a plain indexed nullable column, matching the session_id convention used
    # elsewhere for soft references (e.g. clinical adverse_events).
    session_id: Mapped[str | None] = mapped_column(String(16))
    user_id: Mapped[str | None] = mapped_column(
        String(16), ForeignKey("users.id", ondelete="SET NULL")
    )
    timing: Mapped[str] = mapped_column(String(8), nullable=False)
    responses_json: Mapped[str] = mapped_column(Text, default="{}")
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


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


class OperationalObservationRecord(Base):
    """Privacy-minimised append-only operational signal."""

    __tablename__ = "operational_observations"
    __table_args__ = (
        Index("uq_operational_observation_replay", "owner_id", "idempotency_key", unique=True),
        Index("ix_operational_observation_dashboard", "owner_id", "domain", "occurred_at"),
        Index("ix_operational_observation_retention", "owner_id", "expires_at"),
    )

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    domain: Mapped[str] = mapped_column(String(32), nullable=False)
    signal: Mapped[str] = mapped_column(String(32), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    correlation_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    trace_sha256: Mapped[str | None] = mapped_column(String(64))
    value: Mapped[float | None] = mapped_column(Float)
    unit: Mapped[str | None] = mapped_column(String(32))
    alert_id: Mapped[str | None] = mapped_column(String(64))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class OperationalAlertRecord(Base):
    """Deduplicated operational incident state."""

    __tablename__ = "operational_alerts"
    __table_args__ = (
        Index("uq_operational_alert_incident", "owner_id", "incident_sha256", unique=True),
        Index("ix_operational_alert_dashboard", "owner_id", "domain", "state"),
    )

    alert_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    incident_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    domain: Mapped[str] = mapped_column(String(32), nullable=False)
    signal: Mapped[str] = mapped_column(String(32), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    occurrence_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OperationalPageRecord(Base):
    """Exactly-once local page outbox entry for one alert."""

    __tablename__ = "operational_pages"
    __table_args__ = (
        Index("uq_operational_page_alert", "alert_id", unique=True),
        Index("ix_operational_page_dashboard", "owner_id", "state", "created_at"),
    )

    page_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    alert_id: Mapped[str] = mapped_column(String(64), nullable=False)
    state: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OperationalProjectionRecord(Base):
    """Reconciled digest-only projection of authoritative durable state."""

    __tablename__ = "operational_projections"
    __table_args__ = (
        Index(
            "uq_operational_projection_identity",
            "owner_id",
            "domain",
            "projection_key_sha256",
            unique=True,
        ),
        Index("ix_operational_projection_dashboard", "owner_id", "domain"),
    )

    projection_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    domain: Mapped[str] = mapped_column(String(32), nullable=False)
    projection_key_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    state_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    observed_count: Mapped[int] = mapped_column(Integer, nullable=False)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class OperationalReconciliationRecord(Base):
    """Durable replay receipt for one reconciliation request."""

    __tablename__ = "operational_reconciliations"
    __table_args__ = (
        Index("uq_operational_reconciliation_replay", "owner_id", "idempotency_key", unique=True),
    )

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    result_json: Mapped[str] = mapped_column(Text, nullable=False)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class BodyProfileRecord(Base):
    """Stable owner-scoped identity and optimistic profile revision."""

    __tablename__ = "body_profiles"
    __table_args__ = (Index("uq_body_profile_owner", "owner_id", unique=True),)

    profile_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    current_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class BodyProfileRevisionRecord(Base):
    """Immutable encrypted Body and Sensory Profile snapshot."""

    __tablename__ = "body_profile_revisions"
    __table_args__ = (
        Index("uq_body_profile_revision", "profile_id", "revision", unique=True),
        Index("uq_body_profile_replay", "owner_id", "idempotency_key", unique=True),
        Index("ix_body_profile_owner_created", "owner_id", "created_at"),
    )

    row_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_gen_id)
    profile_id: Mapped[str] = mapped_column(String(64), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    schema_version: Mapped[str] = mapped_column(String(64), nullable=False)
    notice_version: Mapped[str] = mapped_column(String(64), nullable=False)
    purpose_id: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    fields_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    field_ids_json: Mapped[str] = mapped_column(Text, nullable=False)
    previous_digest: Mapped[str | None] = mapped_column(String(64))
    digest: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ContextProfileRecord(Base):
    """Stable owner-scoped identity and optimistic context revision."""

    __tablename__ = "context_profiles"
    __table_args__ = (Index("uq_context_profile_owner", "owner_id", unique=True),)

    context_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    current_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    current_digest: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ContextEventRecord(Base):
    """Immutable encrypted short-retention context event."""

    __tablename__ = "context_events"
    __table_args__ = (
        Index("uq_context_event_revision", "context_id", "revision", unique=True),
        Index("uq_context_event_replay", "owner_id", "idempotency_key", unique=True),
        Index("ix_context_event_retention", "owner_id", "expires_at"),
    )

    event_id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_gen_id)
    context_id: Mapped[str] = mapped_column(String(64), nullable=False)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False)
    schema_version: Mapped[str] = mapped_column(String(64), nullable=False)
    notice_version: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    fields_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    field_ids_json: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    previous_digest: Mapped[str | None] = mapped_column(String(64))
    digest: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PersonalDataFieldTombstoneRecord(Base):
    """Value-free evidence that owner-requested field values were redacted."""

    __tablename__ = "personal_data_field_tombstones"
    __table_args__ = (
        Index(
            "uq_personal_field_tombstone_replay",
            "owner_id",
            "domain",
            "idempotency_key",
            unique=True,
        ),
        Index("ix_personal_field_tombstone_owner", "owner_id", "created_at"),
    )

    tombstone_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    domain: Mapped[str] = mapped_column(String(32), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    field_ids_json: Mapped[str] = mapped_column(Text, nullable=False)
    redacted_records: Mapped[int] = mapped_column(Integer, nullable=False)
    previous_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    resulting_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    prior_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    resulting_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ConstraintCandidateRecord(Base):
    """Immutable owner-scoped candidate package held outside browser custody."""

    __tablename__ = "constraint_candidates"
    __table_args__ = (
        Index(
            "uq_constraint_candidate_owner_id",
            "owner_id",
            "candidate_id",
            unique=True,
        ),
        Index(
            "uq_constraint_candidate_owner_replay",
            "owner_id",
            "idempotency_key",
            unique=True,
        ),
        Index(
            "ix_constraint_candidate_programme",
            "owner_id",
            "programme_id",
            "programme_version",
        ),
    )

    row_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    owner_id: Mapped[str] = mapped_column(String(128), nullable=False)
    candidate_id: Mapped[str] = mapped_column(String(128), nullable=False)
    programme_id: Mapped[str] = mapped_column(String(128), nullable=False)
    programme_version: Mapped[str] = mapped_column(String(128), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    registration_json: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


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
