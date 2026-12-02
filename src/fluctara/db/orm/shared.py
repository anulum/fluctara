# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Shared persistence ORM models
"""Shared persistence ORM models."""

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
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )
