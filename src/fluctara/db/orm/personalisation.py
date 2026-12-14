# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Personalisation and private-profile ORM models
"""Personalisation and private-profile ORM models."""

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

from fluctara.db.orm.base import Base, _gen_id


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
        Index("uq_body_profile_digest", "digest", unique=True),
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
    digest: Mapped[str] = mapped_column(String(64), nullable=False)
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
        Index("uq_context_event_digest", "digest", unique=True),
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
    digest: Mapped[str] = mapped_column(String(64), nullable=False)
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
