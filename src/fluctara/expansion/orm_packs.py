# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Expansion Pack Store
"""ORM-backed expansion pack store — packs, installations."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMExpansionPackStore(PersistentEngineMixin):
    """Persistent expansion pack store: packs and per-user installations."""

    _engine_name = "expansion"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def create_pack(self, name: str, version: str, description: str = "") -> dict[str, Any]:
        pid = uuid.uuid4().hex[:16]
        data = {
            "pack_id": pid,
            "name": name,
            "version": version,
            "description": description,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("pack", pid, data)
        return data

    def get_pack(self, pack_id: str) -> dict[str, Any] | None:
        return self._load("pack", pack_id)

    def list_packs(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("pack", limit=limit)

    def install_pack(self, pack_id: str, user_id: str) -> dict[str, Any]:
        iid = uuid.uuid4().hex[:16]
        data = {
            "installation_id": iid,
            "pack_id": pack_id,
            "user_id": user_id,
            "installed_at": datetime.now(UTC).isoformat(),
        }
        self._store("installation", iid, data, user_id=user_id)
        return data

    def uninstall_pack(self, installation_id: str) -> bool:
        return self._delete("installation", installation_id)

    def list_installations(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("installation", user_id=user_id, limit=limit)
