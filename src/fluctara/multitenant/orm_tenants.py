# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Tenant Store
"""ORM-backed tenant store — tenants, members and tenant configs."""

from __future__ import annotations

import math
import uuid
from copy import deepcopy
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin
from fluctara.multitenant.suite import AuditEntry

_METER = "_usage_meter"
USAGE_HISTORY_LIMIT = 500


def _metadata(row: dict[str, Any]) -> dict[str, Any]:
    """Keep counters and actor history out of ordinary tenant responses."""
    return {key: value for key, value in row.items() if key != _METER}


class ORMTenantStore(PersistentEngineMixin):
    """Persistent tenant store: tenants, members and tenant configs."""

    _engine_name = "multitenant"

    def __init__(self, db: Session | None = None) -> None:
        """Initialise the tenant store with an optional SQLAlchemy session."""
        self._init_persistent(db)

    def create_tenant(self, name: str, owner_id: str) -> dict[str, Any]:
        """Create and persist a tenant owned by ``owner_id``."""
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
        """Return a tenant record by ID, or ``None`` if absent."""
        row = self._load("tenant", tenant_id)
        return _metadata(row) if row is not None else None

    def list_tenants(self, limit: int = 50) -> list[dict[str, Any]]:
        """List up to ``limit`` persisted tenants."""
        return [_metadata(row) for row in self._list_entities("tenant", limit=limit)]

    def list_tenants_visible_to(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        """Tenants the caller may see: those they own plus those they belong to.

        Ownership is the stored owner scope; membership is resolved from the
        caller's own member rows without a silent 100-row cap. Never returns
        tenants the caller has no relationship with — the route layer relies on
        this to avoid leaking the whole tenant table to any authenticated user.
        """
        visible = {
            t["tenant_id"]: t for t in self._list_entities("tenant", user_id=user_id, limit=None)
        }
        for member in self._list_entities("member", user_id=user_id, limit=None):
            tid = member.get("tenant_id")
            if tid and tid not in visible:
                tenant = self._load("tenant", tid)
                if tenant is not None:
                    visible[tid] = tenant
        return [_metadata(row) for row in list(visible.values())[:limit]]

    def update_tenant(self, tenant_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        """Atomically merge ``updates`` into a tenant, syncing ownership if transferred.

        Immutable identity fields (``tenant_id``, ``created_at``) and empty or
        non-string ``owner_id`` values are ignored. Metering is reserved for
        ``record_usage``. A valid ``owner_id`` also
        updates the ``GenericStore.user_id`` owner column. Returns ``None`` if
        the tenant does not exist.
        """
        safe_updates = {
            k: v for k, v in updates.items() if k not in {"tenant_id", "created_at", _METER}
        }
        new_owner: str | None = None
        if "owner_id" in safe_updates:
            candidate = safe_updates["owner_id"]
            if isinstance(candidate, str) and candidate:
                new_owner = candidate
            else:
                safe_updates.pop("owner_id")

        def _merge(tenant: dict[str, Any]) -> dict[str, Any]:
            tenant.update(safe_updates)
            return tenant

        row = self._mutate("tenant", tenant_id, _merge, user_id=new_owner)
        return _metadata(row) if row is not None else None

    def record_usage(
        self, tenant_id: str, actor: str, metric: str, value: float = 1.0
    ) -> dict[str, float] | None:
        """Commit a finite delta and its audit entry together, or return None if deleted.

        The tenant row owns both values, so an update cannot recreate a deleted
        tenant. A version conflict recomputes the total on the latest row.
        """
        entry_id = uuid.uuid4().hex
        timestamp = datetime.now(UTC).isoformat()

        def _increment(row: dict[str, Any]) -> dict[str, Any]:
            """Build a replacement without modifying a previously returned snapshot."""
            meter = row.get(_METER, {})
            counters = dict(meter.get("counters", {}))
            total = counters.get(metric, 0.0) + value
            if not math.isfinite(total):
                raise OverflowError("Usage total must be finite")
            counters[metric] = total
            event = AuditEntry(
                entry_id=entry_id,
                tenant_id=tenant_id,
                actor=actor,
                action="record_usage",
                resource=f"usage/{metric}",
                timestamp=timestamp,
                details={"metric": metric, "value": value, "total": total},
            )
            history = [*meter.get("history", ()), asdict(event)]
            return {
                **row,
                _METER: {"counters": counters, "history": history[-USAGE_HISTORY_LIMIT:]},
            }

        result = self._mutate("tenant", tenant_id, _increment)
        return dict(result[_METER]["counters"]) if result is not None else None

    def get_usage(self, tenant_id: str) -> dict[str, float]:
        """Return a snapshot of tenant counters, empty before the first write."""
        row = self._load("tenant", tenant_id) or {}
        return dict(row.get(_METER, {}).get("counters", {}))

    def get_audit_log(self, tenant_id: str, limit: int = 50) -> list[dict[str, Any]]:
        """Read the latest usage events in commit order, independently of the stored row."""
        row = self._load("tenant", tenant_id) or {}
        history = row.get(_METER, {}).get("history", [])
        return deepcopy(list(history[-limit:]))

    def delete_tenant(self, tenant_id: str) -> bool:
        """Delete a tenant along with its members and config. Returns ``False`` if absent."""
        if not self._delete("tenant", tenant_id):
            return False
        self._delete("tenant_config", tenant_id)
        for member in self.list_members(tenant_id, limit=None):
            self._delete("member", str(member["member_id"]))
        return True

    def add_member(self, tenant_id: str, user_id: str, role: str = "member") -> dict[str, Any]:
        """Add ``user_id`` as a member of ``tenant_id`` with ``role``."""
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

    def list_members(self, tenant_id: str, limit: int | None = 100) -> list[dict[str, Any]]:
        """Members of a single tenant, filtered before applying ``limit``."""
        members = self._list_entities("member", limit=None)
        scoped = [m for m in members if m.get("tenant_id") == tenant_id]
        return scoped[:limit]

    def get_member(self, member_id: str) -> dict[str, Any] | None:
        """Return a member record by ID, or ``None`` if absent."""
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
        """Atomically change a member's role within its own tenant."""

        def _set_role(member: dict[str, Any]) -> dict[str, Any] | None:
            if member.get("tenant_id") != tenant_id:
                return None
            member["role"] = role
            return member

        return self._mutate("member", member_id, _set_role)

    def set_tenant_config(self, tenant_id: str, config: dict[str, Any]) -> dict[str, Any]:
        """Persist a configuration dictionary for ``tenant_id``."""
        data = {
            "tenant_id": tenant_id,
            "config": dict(config),
            "updated_at": datetime.now(UTC).isoformat(),
        }
        self._store("tenant_config", tenant_id, data)
        return data

    def get_tenant_config(self, tenant_id: str) -> dict[str, Any] | None:
        """Return the configuration record for ``tenant_id``, or ``None`` if absent."""
        return self._load("tenant_config", tenant_id)
