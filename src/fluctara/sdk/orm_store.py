# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM SDK Store
"""ORM-backed SDK store — API keys and usage logs."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMSDKStore(PersistentEngineMixin):
    """Persistent SDK store: API keys and usage logs."""

    _engine_name = "sdk"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def create_api_key(
        self, user_id: str, label: str = "", scopes: list[str] | None = None
    ) -> dict[str, Any]:
        kid = uuid.uuid4().hex[:16]
        secret = uuid.uuid4().hex
        data = {
            "key_id": kid,
            "user_id": user_id,
            "label": label,
            "secret_prefix": secret[:8],
            "scopes": scopes or ["read"],
            "active": True,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("api_key", kid, data, user_id=user_id)
        return {**data, "secret": secret}

    def get_api_key(self, key_id: str) -> dict[str, Any] | None:
        return self._load("api_key", key_id)

    def revoke_api_key(self, key_id: str) -> dict[str, Any] | None:
        k = self._load("api_key", key_id)
        if not k:
            return None
        k["active"] = False
        k["revoked_at"] = datetime.now(UTC).isoformat()
        self._store("api_key", key_id, k)
        return k

    def list_api_keys(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("api_key", user_id=user_id, limit=limit)

    def log_usage(self, key_id: str, endpoint: str, status_code: int = 200) -> dict[str, Any]:
        lid = uuid.uuid4().hex[:16]
        data = {
            "log_id": lid,
            "key_id": key_id,
            "endpoint": endpoint,
            "status_code": status_code,
            "logged_at": datetime.now(UTC).isoformat(),
        }
        self._store("usage_log", lid, data)
        return data

    def list_usage_logs(self, limit: int = 100) -> list[dict[str, Any]]:
        return self._list_entities("usage_log", limit=limit)
