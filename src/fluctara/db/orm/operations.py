# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Operational observability ORM models
"""Operational observability ORM models."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from fluctara.db.orm.base import Base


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
