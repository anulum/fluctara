# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Hub Connection Store
"""ORM-backed hub connection store — hubs and their connections."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMHubConnectionStore(PersistentEngineMixin):
    """Persistent hub connection store: hubs and their connections."""

    _engine_name = "hub"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def create_hub(self, name: str, owner_id: str, description: str = "") -> dict[str, Any]:
        hid = uuid.uuid4().hex[:16]
        data = {
            "hub_id": hid,
            "name": name,
            "owner_id": owner_id,
            "description": description,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("hub", hid, data, user_id=owner_id)
        return data

    def get_hub(self, hub_id: str) -> dict[str, Any] | None:
        return self._load("hub", hub_id)

    def list_hubs(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("hub", limit=limit)

    def delete_hub(self, hub_id: str) -> bool:
        return self._delete("hub", hub_id)

    def connect(self, hub_id: str, device_id: str, user_id: str = "") -> dict[str, Any]:
        cid = uuid.uuid4().hex[:16]
        data = {
            "connection_id": cid,
            "hub_id": hub_id,
            "device_id": device_id,
            "user_id": user_id,
            "connected_at": datetime.now(UTC).isoformat(),
        }
        self._store("connection", cid, data, user_id=user_id or None)
        return data

    def disconnect(self, connection_id: str) -> bool:
        return self._delete("connection", connection_id)

    def list_connections(self, limit: int = 100) -> list[dict[str, Any]]:
        return self._list_entities("connection", limit=limit)
