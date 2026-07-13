# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Mobile Device Store
"""ORM-backed mobile device store — devices and push tokens."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMMobileDeviceStore(PersistentEngineMixin):
    """Persistent mobile device store: devices and push tokens."""

    _engine_name = "mobile"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def register_device(self, user_id: str, platform: str, model: str = "") -> dict[str, Any]:
        did = uuid.uuid4().hex[:16]
        data = {
            "device_id": did,
            "user_id": user_id,
            "platform": platform,
            "model": model,
            "registered_at": datetime.now(UTC).isoformat(),
        }
        self._store("device", did, data, user_id=user_id)
        return data

    def get_device(self, device_id: str) -> dict[str, Any] | None:
        return self._load("device", device_id)

    def list_devices(self, user_id: str, limit: int = 20) -> list[dict[str, Any]]:
        return self._list_entities("device", user_id=user_id, limit=limit)

    def register_push_token(self, user_id: str, device_id: str, token: str) -> dict[str, Any]:
        data = {
            "device_id": device_id,
            "user_id": user_id,
            "token": token,
            "registered_at": datetime.now(UTC).isoformat(),
        }
        self._store("push_token", device_id, data, user_id=user_id)
        return data

    def get_push_token(self, device_id: str) -> dict[str, Any] | None:
        return self._load("push_token", device_id)

    def revoke_push_token(self, device_id: str) -> bool:
        return self._delete("push_token", device_id)
