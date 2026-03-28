# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""ORM-backed protocol generation engine — generated protocols."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMProtocolGenEngine(PersistentEngineMixin):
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
