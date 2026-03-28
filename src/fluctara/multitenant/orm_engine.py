# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""ORM-backed multitenant engine — tenants, members, configs."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMMultitenantEngine(PersistentEngineMixin):
    _engine_name = "multitenant"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def create_tenant(self, name: str, owner_id: str) -> dict[str, Any]:
        tid = uuid.uuid4().hex[:16]
        data = {
            "tenant_id": tid,
            "name": name,
            "owner_id": owner_id,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("tenant", tid, data, user_id=owner_id)
        return data

    def get_tenant(self, tenant_id: str) -> dict[str, Any] | None:
        return self._load("tenant", tenant_id)

    def list_tenants(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("tenant", limit=limit)

    def add_member(self, tenant_id: str, user_id: str, role: str = "member") -> dict[str, Any]:
        mid = uuid.uuid4().hex[:16]
        data = {
            "member_id": mid,
            "tenant_id": tenant_id,
            "user_id": user_id,
            "role": role,
            "added_at": datetime.now(UTC).isoformat(),
        }
        self._store("member", mid, data, user_id=user_id)
        return data

    def list_members(self, user_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        return self._list_entities("member", user_id=user_id, limit=limit)

    def set_tenant_config(self, tenant_id: str, config: dict[str, Any]) -> dict[str, Any]:
        data = {
            "tenant_id": tenant_id,
            "config": config,
            "updated_at": datetime.now(UTC).isoformat(),
        }
        self._store("tenant_config", tenant_id, data)
        return data

    def get_tenant_config(self, tenant_id: str) -> dict[str, Any] | None:
        return self._load("tenant_config", tenant_id)
