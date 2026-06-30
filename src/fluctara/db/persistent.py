# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Persistent
"""PersistentEngineMixin — drop-in replacement for in-memory dicts.

Engines inherit this mixin and call _store / _load / _delete / _list_entities
instead of reading/writing self._dict[key]. Data goes to the GenericStore table.
When no DB session is provided, falls back to in-memory storage so tests and
CLI usage work without a database.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from fluctara.db.models import GenericStore


class PersistentEngineMixin:
    """Mixin that gives any engine persistent storage via GenericStore.

    Usage:
        class MyEngine(PersistentEngineMixin):
            _engine_name = "my_engine"

            def __init__(self, db: Session | None = None):
                self._init_persistent(db)

            def create_item(self, item_id: str, data: dict) -> dict:
                self._store("item", item_id, data)
                return data

            def get_item(self, item_id: str) -> dict | None:
                return self._load("item", item_id)
    """

    _engine_name: str = "unknown"

    def _init_persistent(self, db: Session | None = None) -> None:
        self._db: Session | None = db
        self._mem: dict[str, dict[str, Any]] = {}

    def _commit(self) -> None:
        """Commit, rolling back on failure so the session stays usable mid-request."""
        assert self._db is not None
        try:
            self._db.commit()
        except Exception:
            self._db.rollback()
            raise

    def _store(
        self,
        entity_type: str,
        entity_id: str,
        data: dict[str, Any],
        user_id: str | None = None,
    ) -> None:
        """Persist an entity via an atomic upsert; in-memory fallback otherwise.

        A single ``INSERT ... ON CONFLICT (engine, entity_type, entity_id) DO
        UPDATE`` collapses concurrent writers to one row, replacing the prior
        query-then-add that let two requests both miss the lookup and insert
        duplicate rows. An omitted ``user_id`` keeps the stored owner.

        Parameters
        ----------
        entity_type:
            Logical kind of the entity within this engine.
        entity_id:
            Identifier unique per ``(engine, entity_type)``.
        data:
            JSON-serialisable payload stored as the entity state.
        user_id:
            Owning account; ``None`` preserves any existing owner on update.
        """
        if self._db is not None:
            payload = json.dumps(data, default=str)
            stmt = sqlite_insert(GenericStore).values(
                engine=self._engine_name,
                entity_type=entity_type,
                entity_id=entity_id,
                user_id=user_id,
                data_json=payload,
            )
            stmt = stmt.on_conflict_do_update(
                index_elements=["engine", "entity_type", "entity_id"],
                set_={
                    "data_json": payload,
                    "user_id": func.coalesce(stmt.excluded.user_id, GenericStore.user_id),
                    "updated_at": datetime.now(UTC),
                },
            )
            self._db.execute(stmt)
            self._commit()
        else:
            key = f"{entity_type}:{entity_id}"
            self._mem[key] = data

    def _load(self, entity_type: str, entity_id: str) -> dict[str, Any] | None:
        """Load an entity by type and ID."""
        if self._db is not None:
            row = (
                self._db.query(GenericStore)
                .filter(
                    GenericStore.engine == self._engine_name,
                    GenericStore.entity_type == entity_type,
                    GenericStore.entity_id == entity_id,
                )
                .first()
            )
            return json.loads(row.data_json) if row else None
        key = f"{entity_type}:{entity_id}"
        return self._mem.get(key)

    def _delete(self, entity_type: str, entity_id: str) -> bool:
        """Delete an entity."""
        if self._db is not None:
            row = (
                self._db.query(GenericStore)
                .filter(
                    GenericStore.engine == self._engine_name,
                    GenericStore.entity_type == entity_type,
                    GenericStore.entity_id == entity_id,
                )
                .first()
            )
            if row is None:
                return False
            self._db.delete(row)
            self._commit()
            return True
        key = f"{entity_type}:{entity_id}"
        return self._mem.pop(key, None) is not None

    def _list_entities(
        self,
        entity_type: str,
        user_id: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """List all entities of a given type, optionally filtered by user."""
        if self._db is not None:
            q = self._db.query(GenericStore).filter(
                GenericStore.engine == self._engine_name,
                GenericStore.entity_type == entity_type,
            )
            if user_id is not None:
                q = q.filter(GenericStore.user_id == user_id)
            rows = q.order_by(GenericStore.created_at.desc()).limit(limit).all()
            return [json.loads(r.data_json) for r in rows]
        prefix = f"{entity_type}:"
        results = []
        for k, v in self._mem.items():
            if k.startswith(prefix):
                if user_id is not None and v.get("user_id") != user_id:
                    continue
                results.append(v)
        return results[:limit]

    def _count_entities(self, entity_type: str, user_id: str | None = None) -> int:
        """Count entities of a given type."""
        if self._db is not None:
            q = self._db.query(GenericStore).filter(
                GenericStore.engine == self._engine_name,
                GenericStore.entity_type == entity_type,
            )
            if user_id is not None:
                q = q.filter(GenericStore.user_id == user_id)
            return int(q.count())
        prefix = f"{entity_type}:"
        count = 0
        for k, v in self._mem.items():
            if k.startswith(prefix):
                if user_id is not None and v.get("user_id") != user_id:
                    continue
                count += 1
        return count
