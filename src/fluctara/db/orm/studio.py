# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Experimental Lab ORM models
"""Owner-scoped Studio roots and immutable encrypted revision custody."""

from datetime import datetime

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from fluctara.db.orm.base import Base


class StudioProjectRecord(Base):
    """Mutable revision pointer; project content exists only in revision records."""

    __tablename__ = "studio_projects"
    __table_args__ = (CheckConstraint("current_revision >= 1", name="ck_studio_head_positive"),)
    owner_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deletion_key: Mapped[str | None] = mapped_column(String(128), nullable=True)
    current_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class StudioRevisionRecord(Base):
    """Encrypted content with an owner-scoped replay key and immutable revision identity."""

    __tablename__ = "studio_revisions"
    __table_args__ = (
        ForeignKeyConstraint(
            ["owner_id", "project_id"], ["studio_projects.owner_id", "studio_projects.project_id"]
        ),
        UniqueConstraint("owner_id", "idempotency_key", name="uq_studio_revision_replay"),
        CheckConstraint("revision >= 1", name="ck_studio_revision_positive"),
    )
    owner_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    project_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    revision: Mapped[int] = mapped_column(Integer, primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    request_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    content_ciphertext: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
