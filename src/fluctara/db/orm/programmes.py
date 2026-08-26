# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Programme catalogue ORM models
"""Programme catalogue ORM models."""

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

from fluctara.db.orm.base import Base, _utcnow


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
