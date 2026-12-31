# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multitenant
"""REST endpoints for multi-tenant management — ORM-backed.

Every route is scoped to the authenticated caller's relationship with the
tenant: read routes require the caller to own or belong to the tenant, and
mutating routes (tenant settings, membership, usage) require an owner/admin
role. Only an owner deletes the tenant and gives, changes or removes the role of an
owner, and nobody sets the plan here. A caller with no relationship to a tenant
cannot tell whether it exists (such requests return 404, never 403), so the tenant
table is not enumerable by any authenticated user.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db
from fluctara.multitenant.orm_tenants import USAGE_HISTORY_LIMIT, ORMTenantStore

router = APIRouter(
    prefix="/api/v1/tenants",
    tags=["tenants"],
    dependencies=[Depends(get_current_user_id)],
)

# Roles that may change tenant settings, membership, or metered usage.
_ADMIN_ROLES = frozenset({"owner", "admin"})

TenantRole = Literal["owner", "admin", "member"]
"""The roles that a member can be given."""


def _require_tenant(result: dict[str, Any] | None) -> dict[str, Any]:
    """Translate a missing tenant, including deletion during a write, to HTTP 404."""
    if result is None:
        raise HTTPException(404, "Tenant not found")
    return result


def _engine(db: Session = Depends(get_db)) -> ORMTenantStore:
    return ORMTenantStore(db=db)


def _effective_role(eng: ORMTenantStore, tenant: dict[str, Any], user_id: str) -> str | None:
    """Return the caller's role in a tenant, or ``None`` if they have no relationship.

    The stored owner is always ``owner``; otherwise the caller's member role (if
    any). Kept separate from HTTP concerns so it is trivially testable.
    """
    if tenant.get("owner_id") == user_id:
        return "owner"
    for member in eng.list_members(str(tenant["tenant_id"]), limit=None):
        if member.get("user_id") == user_id:
            return str(member.get("role") or "member")
    return None


def _authorize_tenant(
    eng: ORMTenantStore,
    tenant_id: str,
    user_id: str,
    *,
    require_admin: bool = False,
    require_owner: bool = False,
) -> dict[str, Any]:
    """Load a tenant the caller is entitled to act on, or raise.

    A caller with no relationship to the tenant gets 404 (existence is not
    leaked); a member lacking an admin role gets 403 on admin-only actions, and an
    admin on those of an owner.
    """
    tenant = _require_tenant(eng.get_tenant(tenant_id))
    role = _effective_role(eng, tenant, user_id)
    if role is None:
        raise HTTPException(404, "Tenant not found")
    if require_admin and role not in _ADMIN_ROLES:
        raise HTTPException(403, "Requires tenant owner or admin")
    if require_owner and role != "owner":
        raise HTTPException(403, "Requires tenant owner")
    return tenant


def _authorize_member_change(
    eng: ORMTenantStore, tenant_id: str, user_id: str, member_id: str, new_role: str | None = None
) -> None:
    """Let an admin change members; a member who is or becomes an owner needs an owner."""
    _authorize_tenant(eng, tenant_id, user_id, require_admin=True)
    member = eng.get_member(member_id) or {}
    is_owner = (member.get("tenant_id"), member.get("role")) == (tenant_id, "owner")
    if is_owner or new_role == "owner":
        _authorize_tenant(eng, tenant_id, user_id, require_owner=True)


class CreateTenantRequest(BaseModel):
    """Payload for creating a new tenant owned by the authenticated caller."""

    name: str
    slug: str
    plan: str = "free"
    # Accepted for request-shape compatibility but ignored: ownership is always
    # bound to the authenticated caller (see create_tenant), never to a
    # client-supplied id, which would let a user plant a tenant under another
    # identity.
    owner_user_id: str = ""


class UpdateTenantRequest(BaseModel):
    """Payload for patching mutable tenant metadata; a ``plan`` is refused."""

    name: str | None = None
    plan: str | None = None
    branding: dict[str, Any] | None = None
    custom_domain: str | None = None


class AddMemberRequest(BaseModel):
    """Payload for adding a member with an assigned role to a tenant."""

    user_id: str
    role: TenantRole = "member"


@router.post("/")
def create_tenant(
    req: CreateTenantRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMTenantStore = Depends(_engine),
) -> Any:
    """Create a tenant owned by the authenticated caller."""
    # The creator owns the tenant; req.owner_user_id is deliberately ignored.
    return eng.create_tenant(req.name, user_id)


@router.get("/")
def list_tenants(
    user_id: str = Depends(get_current_user_id),
    eng: ORMTenantStore = Depends(_engine),
) -> Any:
    """List tenants the authenticated caller owns or belongs to."""
    # Only tenants the caller owns or belongs to — never the whole table.
    return {"tenants": eng.list_tenants_visible_to(user_id)}


@router.get("/{tenant_id}")
def get_tenant(
    tenant_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMTenantStore = Depends(_engine),
) -> Any:
    """Return one tenant visible to the caller, or HTTP 404."""
    return _authorize_tenant(eng, tenant_id, user_id)


@router.patch("/{tenant_id}")
def update_tenant(
    tenant_id: str,
    req: UpdateTenantRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMTenantStore = Depends(_engine),
) -> Any:
    """Update mutable settings on a tenant where the caller is an owner or admin."""
    _authorize_tenant(eng, tenant_id, user_id, require_admin=True)
    if req.plan is not None:
        raise HTTPException(403, "The plan of a tenant cannot be changed here")
    updates = {k: v for k, v in req.model_dump().items() if v is not None}
    tenant = eng.update_tenant(tenant_id, updates)
    if tenant is None:
        raise HTTPException(404, "Tenant not found")
    return tenant


@router.delete("/{tenant_id}")
def delete_tenant(
    tenant_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMTenantStore = Depends(_engine),
) -> Any:
    """Delete a tenant (and its member/config rows) where the caller is an owner."""
    _authorize_tenant(eng, tenant_id, user_id, require_owner=True)
    if not eng.delete_tenant(tenant_id):
        raise HTTPException(404, "Tenant not found")
    return {"deleted": True}


@router.post("/{tenant_id}/members")
def add_member(
    tenant_id: str,
    req: AddMemberRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMTenantStore = Depends(_engine),
) -> Any:
    """Add a member where the caller is an owner or admin; only an owner adds an owner."""
    _authorize_tenant(
        eng, tenant_id, user_id, require_admin=True, require_owner=req.role == "owner"
    )
    return eng.add_member(tenant_id, req.user_id, req.role)


@router.get("/{tenant_id}/members")
def list_members(
    tenant_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMTenantStore = Depends(_engine),
) -> Any:
    """List members of a tenant visible to the caller."""
    _authorize_tenant(eng, tenant_id, user_id)
    return {"members": eng.list_members(tenant_id)}


@router.delete("/{tenant_id}/members/{member_id}")
def remove_member(
    tenant_id: str,
    member_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMTenantStore = Depends(_engine),
) -> Any:
    """Remove a member where the caller is an owner or admin; only an owner removes an owner."""
    _authorize_member_change(eng, tenant_id, user_id, member_id)
    if not eng.remove_member(tenant_id, member_id):
        raise HTTPException(404, "Member not found")
    return {"removed": True}


@router.patch("/{tenant_id}/members/{member_id}/role")
def update_role(
    tenant_id: str,
    member_id: str,
    role: TenantRole,
    user_id: str = Depends(get_current_user_id),
    eng: ORMTenantStore = Depends(_engine),
) -> Any:
    """Update a member's role as an owner or admin; only an owner gives or takes ``owner``."""
    _authorize_member_change(eng, tenant_id, user_id, member_id, role)
    member = eng.update_member_role(tenant_id, member_id, role)
    if member is None:
        raise HTTPException(404, "Member not found")
    return {"user_id": member["user_id"], "role": member["role"]}


@router.get("/{tenant_id}/usage")
def get_usage(
    tenant_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMTenantStore = Depends(_engine),
) -> Any:
    """Return metered usage for a tenant visible to the caller."""
    _authorize_tenant(eng, tenant_id, user_id)
    return eng.get_usage(tenant_id)


@router.post("/{tenant_id}/usage")
def record_usage(
    tenant_id: str,
    metric: str,
    value: float = Query(1.0, allow_inf_nan=False),
    user_id: str = Depends(get_current_user_id),
    eng: ORMTenantStore = Depends(_engine),
) -> Any:
    """Persist a finite delta and its audit event together and return all updated totals."""
    _authorize_tenant(eng, tenant_id, user_id, require_admin=True)
    try:
        return _require_tenant(eng.record_usage(tenant_id, user_id, metric, value))
    except OverflowError as exc:
        raise HTTPException(422, "Usage total must be finite") from exc


@router.get("/{tenant_id}/audit")
def audit_log(
    tenant_id: str,
    limit: int = Query(50, ge=1, le=USAGE_HISTORY_LIMIT),
    user_id: str = Depends(get_current_user_id),
    eng: ORMTenantStore = Depends(_engine),
) -> Any:
    """Return the latest 1 to 500 persisted usage events in commit order."""
    _authorize_tenant(eng, tenant_id, user_id)
    return {"entries": eng.get_audit_log(tenant_id, limit)}
