# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Generated Protocol Store
"""ORM-backed generated-protocol store — generated protocols."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMGeneratedProtocolStore(PersistentEngineMixin):
    """Persistent generated-protocol store."""

    _engine_name = "protocolgen"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def generate_protocol(
        self,
        user_id: str,
        target: str,
        duration_min: float = 30.0,
        parameters: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        pid = uuid.uuid4().hex[:16]
        data = {
            "protocol_id": pid,
            "user_id": user_id,
            "target": target,
            "duration_min": duration_min,
            "parameters": parameters or {},
            "status": "generated",
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("protocol", pid, data, user_id=user_id)
        return data

    def get_protocol(self, protocol_id: str) -> dict[str, Any] | None:
        return self._load("protocol", protocol_id)

    def list_protocols(self, user_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("protocol", user_id=user_id, limit=limit)

    def delete_protocol(self, protocol_id: str) -> bool:
        return self._delete("protocol", protocol_id)

    def update_protocol(self, protocol_id: str, **fields: Any) -> dict[str, Any] | None:
        p = self._load("protocol", protocol_id)
        if not p:
            return None
        p.update(fields)
        p["updated_at"] = datetime.now(UTC).isoformat()
        self._store("protocol", protocol_id, p)
        return p
