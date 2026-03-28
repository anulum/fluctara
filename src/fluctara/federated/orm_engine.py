# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""ORM-backed federated engine — nodes, sync records."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMFederatedEngine(PersistentEngineMixin):
    _engine_name = "federated"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def register_node(self, address: str, label: str = "", capacity: int = 0) -> dict[str, Any]:
        nid = uuid.uuid4().hex[:16]
        data = {
            "node_id": nid,
            "address": address,
            "label": label,
            "capacity": capacity,
            "status": "active",
            "registered_at": datetime.now(UTC).isoformat(),
        }
        self._store("node", nid, data)
        return data

    def get_node(self, node_id: str) -> dict[str, Any] | None:
        return self._load("node", node_id)

    def list_nodes(self, limit: int = 100) -> list[dict[str, Any]]:
        return self._list_entities("node", limit=limit)

    def deactivate_node(self, node_id: str) -> dict[str, Any] | None:
        n = self._load("node", node_id)
        if not n:
            return None
        n["status"] = "inactive"
        n["deactivated_at"] = datetime.now(UTC).isoformat()
        self._store("node", node_id, n)
        return n

    def record_sync(
        self, source_node: str, target_node: str, records_synced: int
    ) -> dict[str, Any]:
        sid = uuid.uuid4().hex[:16]
        data = {
            "sync_id": sid,
            "source_node": source_node,
            "target_node": target_node,
            "records_synced": records_synced,
            "synced_at": datetime.now(UTC).isoformat(),
        }
        self._store("sync_record", sid, data)
        return data

    def list_syncs(self, limit: int = 100) -> list[dict[str, Any]]:
        return self._list_entities("sync_record", limit=limit)
