# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Repository
"""Generic repository pattern for SQLAlchemy ORM CRUD."""

from __future__ import annotations

from typing import Generic, TypeVar, cast

from sqlalchemy.orm import Session

from fluctara.db.models import Base

T = TypeVar("T", bound=Base)


class BaseRepository(Generic[T]):
    """Generic CRUD repository. Subclass with model_class set."""

    model_class: type[T]

    def __init__(self, db: Session):
        self.db = db

    def get(self, entity_id: str) -> T | None:
        return cast(T | None, self.db.get(self.model_class, entity_id))

    def list_all(self, limit: int = 100, offset: int = 0) -> list[T]:
        attr_name = "id"
        id_col = getattr(self.model_class, attr_name)
        results: list[T] = (
            self.db.query(self.model_class)
            .order_by(id_col.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )
        return results

    def _commit(self) -> None:
        """Commit, rolling back on failure so the session is reusable."""
        try:
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise

    def create(self, entity: T) -> T:
        self.db.add(entity)
        self._commit()
        self.db.refresh(entity)
        return entity

    def update(self, entity: T) -> T:
        self._commit()
        self.db.refresh(entity)
        return entity

    def delete(self, entity_id: str) -> bool:
        entity = self.get(entity_id)
        if entity is None:
            return False
        self.db.delete(entity)
        self._commit()
        return True
