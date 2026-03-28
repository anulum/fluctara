# Fluctara Engine
# License: GNU AGPL v3 | Commercial licensing available
"""Generic repository pattern for SQLAlchemy ORM CRUD."""

from __future__ import annotations

from typing import Generic, TypeVar

from sqlalchemy.orm import Session

from fluctara.db.models import Base

T = TypeVar("T", bound=Base)


class BaseRepository(Generic[T]):
    """Generic CRUD repository. Subclass with model_class set."""

    model_class: type[T]

    def __init__(self, db: Session):
        self.db = db

    def get(self, entity_id: str) -> T | None:
        return self.db.get(self.model_class, entity_id)  # type: ignore[no-any-return]

    def list_all(self, limit: int = 100, offset: int = 0) -> list[T]:
        return (  # type: ignore[no-any-return]
            self.db.query(self.model_class)
            .order_by(self.model_class.id.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )

    def create(self, entity: T) -> T:
        self.db.add(entity)
        self.db.commit()
        self.db.refresh(entity)
        return entity

    def update(self, entity: T) -> T:
        self.db.commit()
        self.db.refresh(entity)
        return entity

    def delete(self, entity_id: str) -> bool:
        entity = self.get(entity_id)
        if entity is None:
            return False
        self.db.delete(entity)
        self.db.commit()
        return True
