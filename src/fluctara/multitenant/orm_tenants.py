# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Tenant Store
"""ORM-backed tenant store — tenants, members and tenant configs."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMTenantStore(PersistentEngineMixin):
    """Persistent tenant store: tenants, members and tenant configs."""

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

    def list_tenants_visible_to(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        """Tenants the caller may see: those they own plus those they belong to.

        Ownership is the stored owner scope; membership is resolved from the
        caller's own member rows. Never returns tenants the caller has no
        relationship with — the route layer relies on this to avoid leaking the
        whole tenant table to any authenticated user.
        """
        visible = {t["tenant_id"]: t for t in self._list_entities("tenant", user_id=user_id)}
        for member in self._list_entities("member", user_id=user_id):
            tid = member.get("tenant_id")
            if tid and tid not in visible:
                tenant = self._load("tenant", tid)
                if tenant is not None:
                    visible[tid] = tenant
        return list(visible.values())[:limit]

    def update_tenant(self, tenant_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        """Merge ``updates`` into a tenant and persist. Returns the stored row,
        or ``None`` if the tenant does not exist. The owner scope is preserved."""
        tenant = self._load("tenant", tenant_id)
        if tenant is None:
            return None
        tenant.update(updates)
        # Keep the owner scope: an omitted user_id preserves the stored owner.
        self._store("tenant", tenant_id, tenant)
        return tenant

    def delete_tenant(self, tenant_id: str) -> bool:
        """Delete a tenant by id. Returns False if it did not exist."""
        return self._delete("tenant", tenant_id)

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

    def list_members(self, tenant_id: str, limit: int = 100) -> list[dict[str, Any]]:
        """Members of a single tenant. Scoped by ``tenant_id`` so a caller never
        sees members of other tenants."""
        members = self._list_entities("member", limit=10_000)
        scoped = [m for m in members if m.get("tenant_id") == tenant_id]
        return scoped[:limit]

    def get_member(self, member_id: str) -> dict[str, Any] | None:
        return self._load("member", member_id)

    def remove_member(self, tenant_id: str, member_id: str) -> bool:
        """Delete a member, but only if it belongs to ``tenant_id``."""
        member = self._load("member", member_id)
        if member is None or member.get("tenant_id") != tenant_id:
            return False
        return self._delete("member", member_id)

    def update_member_role(
        self, tenant_id: str, member_id: str, role: str
    ) -> dict[str, Any] | None:
        """Change a member's role, only within its own tenant."""
        member = self._load("member", member_id)
        if member is None or member.get("tenant_id") != tenant_id:
            return None
        member["role"] = role
        self._store("member", member_id, member, user_id=member.get("user_id"))
        return member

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
