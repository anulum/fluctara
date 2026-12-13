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

from sqlalchemy import inspect
from sqlalchemy.orm import Session

from fluctara.db.models import Base

T = TypeVar("T", bound=Base)


class BaseRepository(Generic[T]):
    """Manage a mapped class with a single string primary key named ``id``.

    Set ``model_class`` on a subclass. A successful write commits all
    changes in the supplied session. Use separate sessions for unrelated
    transactions. The caller remains responsible for closing the session.
    """

    model_class: type[T]

    def __init__(self, db: Session) -> None:
        """Bind the repository to the caller's session."""
        self.db = db

    def get(self, entity_id: str) -> T | None:
        """Return the matching row or None when the key is absent."""
        return cast(T | None, self.db.get(self.model_class, entity_id))

    def list_all(self, limit: int = 100, offset: int = 0) -> list[T]:
        """Return up to 200 rows by descending ID, skipping the first offset rows."""
        if type(limit) is not int or not 1 <= limit <= 200:
            raise ValueError("limit must be an integer from 1 to 200")
        if type(offset) is not int or not 0 <= offset < 2**63:
            raise ValueError("offset must be a nonnegative signed 64-bit integer")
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
        """Insert a new row or finish an insert pending in this session."""
        state = inspect(entity)
        if not isinstance(entity, self.model_class) or not (
            state.transient or (state.pending and state.session is self.db)
        ):
            raise ValueError("create requires a new entity for this repository")
        self.db.add(entity)
        self._commit()
        self.db.refresh(entity)
        return entity

    def update(self, entity: T) -> T:
        """Commit edits to a persistent row in this session and refresh its fields."""
        state = inspect(entity)
        if (
            not isinstance(entity, self.model_class)
            or state.session is not self.db
            or not state.persistent
            or entity in self.db.deleted
        ):
            raise ValueError("update requires a live persistent entity in this session")
        self._commit()
        self.db.refresh(entity)
        return entity

    def delete(self, entity_id: str) -> bool:
        """Delete an existing row or return False for a missing primary key."""
        try:
            entity = self.get(entity_id)
        except Exception:
            # Lookup can autoflush pending changes before the explicit commit.
            self.db.rollback()
            raise
        if entity is None:
            return False
        self.db.delete(entity)
        self._commit()
        return True
