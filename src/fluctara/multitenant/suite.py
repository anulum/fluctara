# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multitenant Suite
"""Multi-tenant suite: tenant lifecycle, members, branding, usage metering, audit."""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class TenantPlan(StrEnum):
    """Name the plans whose member limits and feature sets appear in PLAN_LIMITS."""

    FREE = "free"
    STARTER = "starter"
    PROFESSIONAL = "professional"
    ENTERPRISE = "enterprise"


class MemberRole(StrEnum):
    """Name the standard roles a user can hold within a tenant."""

    OWNER = "owner"
    ADMIN = "admin"
    PRACTITIONER = "practitioner"
    MEMBER = "member"


@dataclass
class Tenant:
    """Hold the live plan, branding, domain and usage counters for one tenant."""

    tenant_id: str
    name: str
    slug: str
    plan: str = "free"
    active: bool = True
    created_at: str = ""
    branding: dict[str, Any] = field(default_factory=dict)
    custom_domain: str | None = None
    max_members: int = 5
    usage: dict[str, Any] = field(default_factory=dict)


@dataclass
class TenantMember:
    """Identify one membership by its own ID, tenant, user, role and UTC join time."""

    member_id: str
    tenant_id: str
    user_id: str
    role: str = "member"
    joined_at: str = ""


@dataclass
class AuditEntry:
    """Describe a tenant event with its actor, action, resource and UTC timestamp."""

    entry_id: str
    tenant_id: str
    actor: str
    action: str
    resource: str
    details: dict[str, Any] = field(default_factory=dict)
    timestamp: str = ""


PLAN_LIMITS: dict[str, dict[str, Any]] = {
    "free": {"max_members": 5, "max_sessions_month": 100, "features": ["basic"]},
    "starter": {"max_members": 20, "max_sessions_month": 1000, "features": ["basic", "analytics"]},
    "professional": {
        "max_members": 100,
        "max_sessions_month": 10000,
        "features": ["basic", "analytics", "clinical", "branding"],
    },
    "enterprise": {"max_members": -1, "max_sessions_month": -1, "features": ["all"]},
}


class MultitenantSuite:
    """In-memory multi-tenant suite: tenants, members, branding, usage metering, audit."""

    def __init__(self) -> None:
        """Start with independent, empty collections of tenants, memberships and audit entries."""
        self._tenants: dict[str, Tenant] = {}
        self._members: dict[str, list[TenantMember]] = {}
        self._audit: dict[str, list[AuditEntry]] = {}

    def create_tenant(
        self, name: str, slug: str, plan: str = "free", owner_user_id: str = ""
    ) -> Tenant:
        """Create a tenant and return its live record.

        A nonempty ``owner_user_id`` adds an owner before the creation event
        is logged. An unrecognised plan keeps its supplied name and uses
        the free plan's member limit.
        """
        tid = uuid.uuid4().hex[:12]
        limits = PLAN_LIMITS.get(plan, PLAN_LIMITS["free"])
        tenant = Tenant(
            tenant_id=tid,
            name=name,
            slug=slug,
            plan=plan,
            max_members=int(limits["max_members"]),
            created_at=datetime.now(UTC).isoformat(),
        )
        self._tenants[tid] = tenant

        if owner_user_id:
            self.add_member(tid, owner_user_id, "owner")

        self._log_audit(tid, owner_user_id or "system", "create_tenant", f"tenant/{tid}")
        return tenant

    def get_tenant(self, tenant_id: str) -> dict[str, Any] | None:
        """Return a snapshot of the tenant, or ``None`` for an unknown ID."""
        t = self._tenants.get(tenant_id)
        return asdict(t) if t else None

    def list_tenants(self) -> list[dict[str, Any]]:
        """Return snapshots of all tenants in creation order, including their usage counters."""
        return [asdict(t) for t in self._tenants.values()]

    def update_tenant(
        self,
        tenant_id: str,
        name: str | None = None,
        plan: str | None = None,
        branding: dict[str, Any] | None = None,
        custom_domain: str | None = None,
    ) -> Tenant | None:
        """Apply supplied changes and return the live tenant, or ``None`` if absent.

        A nonempty plan updates the member limit without removing members.
        Branding keys merge into the existing mapping. An empty name or plan
        leaves that value alone. Pass an empty domain to clear the string
        or ``None`` to keep the current domain.
        """
        t = self._tenants.get(tenant_id)
        if not t:
            return None
        if name:
            t.name = name
        if plan:
            t.plan = plan
            t.max_members = int(PLAN_LIMITS.get(plan, PLAN_LIMITS["free"])["max_members"])
        if branding:
            t.branding.update(branding)
        if custom_domain is not None:
            t.custom_domain = custom_domain
        self._log_audit(tenant_id, "admin", "update_tenant", f"tenant/{tenant_id}")
        return t

    def delete_tenant(self, tenant_id: str) -> bool:
        """Remove the tenant and its memberships, returning whether it existed.

        The suite keeps its separate audit history for the lifetime of this
        instance. Deletion does not invalidate records already held by callers.
        """
        t = self._tenants.pop(tenant_id, None)
        if t:
            self._members.pop(tenant_id, None)
            return True
        return False

    # --- Members ---

    def add_member(self, tenant_id: str, user_id: str, role: str = "member") -> TenantMember | None:
        """Append a membership and return it, or return ``None`` for an unknown tenant.

        The caller is responsible for checking plan limits and duplicate
        memberships before adding a user.
        """
        if tenant_id not in self._tenants:
            return None
        mid = uuid.uuid4().hex[:12]
        member = TenantMember(
            member_id=mid,
            tenant_id=tenant_id,
            user_id=user_id,
            role=role,
            joined_at=datetime.now(UTC).isoformat(),
        )
        self._members.setdefault(tenant_id, []).append(member)
        self._log_audit(tenant_id, "admin", "add_member", f"member/{user_id}", {"role": role})
        return member

    def list_members(self, tenant_id: str) -> list[dict[str, Any]]:
        """Return membership snapshots in join order, or an empty list for an unknown tenant."""
        return [asdict(m) for m in self._members.get(tenant_id, [])]

    def remove_member(self, tenant_id: str, user_id: str) -> bool:
        """Remove all memberships of this user in the tenant and report whether any existed."""
        members = self._members.get(tenant_id, [])
        before = len(members)
        self._members[tenant_id] = [m for m in members if m.user_id != user_id]
        removed = len(self._members[tenant_id]) < before
        if removed:
            self._log_audit(tenant_id, "admin", "remove_member", f"member/{user_id}")
        return removed

    def update_member_role(self, tenant_id: str, user_id: str, role: str) -> TenantMember | None:
        """Update the first matching membership in this tenant, or return ``None`` if absent."""
        for m in self._members.get(tenant_id, []):
            if m.user_id == user_id:
                m.role = role
                self._log_audit(
                    tenant_id, "admin", "update_role", f"member/{user_id}", {"role": role}
                )
                return m
        return None

    # --- Usage ---

    def record_usage(self, tenant_id: str, metric: str, value: float = 1.0) -> dict[str, Any]:
        """Add ``value`` to a tenant metric and return a copy of all current counters.

        A new metric starts at zero. An unknown tenant returns an empty
        mapping without creating a counter.
        """
        t = self._tenants.get(tenant_id)
        if not t:
            return {}
        t.usage[metric] = t.usage.get(metric, 0) + value
        return dict(t.usage)

    def get_usage(self, tenant_id: str) -> dict[str, Any]:
        """Return a copy of the accumulated counters, empty for a new or unknown tenant."""
        t = self._tenants.get(tenant_id)
        return dict(t.usage) if t else {}

    # --- Audit ---

    def _log_audit(
        self,
        tenant_id: str,
        actor: str,
        action: str,
        resource: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        """Append an event with a new ID and UTC timestamp to the tenant history."""
        entry = AuditEntry(
            entry_id=uuid.uuid4().hex[:12],
            tenant_id=tenant_id,
            actor=actor,
            action=action,
            resource=resource,
            details=details or {},
            timestamp=datetime.now(UTC).isoformat(),
        )
        self._audit.setdefault(tenant_id, []).append(entry)

    def get_audit_log(self, tenant_id: str, limit: int = 50) -> list[dict[str, Any]]:
        """Return the most recent entries in chronological order as independent snapshots.

        Use a positive ``limit`` to bound the result. A limit of zero returns
        the complete history.
        """
        entries = self._audit.get(tenant_id, [])
        return [asdict(e) for e in entries[-limit:]]
