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
role. A caller with no relationship to a tenant cannot tell whether it exists
(such requests return 404, never 403), so the tenant table is not enumerable by
any authenticated user.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db
from fluctara.multitenant.engine import MultitenantEngine
from fluctara.multitenant.orm_engine import ORMMultitenantEngine

router = APIRouter(
    prefix="/api/v1/tenants",
    tags=["tenants"],
    dependencies=[Depends(get_current_user_id)],
)

# Roles that may change tenant settings, membership, or metered usage.
_ADMIN_ROLES = frozenset({"owner", "admin"})

_inmem: MultitenantEngine | None = None


def _get_inmem() -> MultitenantEngine:
    global _inmem
    if _inmem is None:
        _inmem = MultitenantEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMMultitenantEngine:
    return ORMMultitenantEngine(db=db)


def _effective_role(eng: ORMMultitenantEngine, tenant: dict[str, Any], user_id: str) -> str | None:
    """The caller's role in a tenant, or ``None`` if they have no relationship.

    The stored owner is always ``owner``; otherwise the caller's member role (if
    any). Kept separate from HTTP concerns so it is trivially testable.
    """
    if tenant.get("owner_id") == user_id:
        return "owner"
    for member in eng.list_members(str(tenant["tenant_id"]), limit=10_000):
        if member.get("user_id") == user_id:
            return str(member.get("role") or "member")
    return None


def _authorize_tenant(
    eng: ORMMultitenantEngine,
    tenant_id: str,
    user_id: str,
    *,
    require_admin: bool = False,
) -> dict[str, Any]:
    """Load a tenant the caller is entitled to act on, or raise.

    A caller with no relationship to the tenant gets 404 (existence is not
    leaked); a member lacking an admin role gets 403 on admin-only actions.
    """
    tenant = eng.get_tenant(tenant_id)
    role = _effective_role(eng, tenant, user_id) if tenant is not None else None
    if tenant is None or role is None:
        raise HTTPException(404, "Tenant not found")
    if require_admin and role not in _ADMIN_ROLES:
        raise HTTPException(403, "Requires tenant owner or admin")
    return tenant


class CreateTenantRequest(BaseModel):
    name: str
    slug: str
    plan: str = "free"
    # Accepted for request-shape compatibility but ignored: ownership is always
    # bound to the authenticated caller (see create_tenant), never to a
    # client-supplied id, which would let a user plant a tenant under another
    # identity.
    owner_user_id: str = ""


class UpdateTenantRequest(BaseModel):
    name: str | None = None
    plan: str | None = None
    branding: dict[str, Any] | None = None
    custom_domain: str | None = None


class AddMemberRequest(BaseModel):
    user_id: str
    role: str = "member"


@router.post("/")
def create_tenant(
    req: CreateTenantRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMMultitenantEngine = Depends(_engine),
) -> Any:
    # The creator owns the tenant; req.owner_user_id is deliberately ignored.
    return eng.create_tenant(req.name, user_id)


@router.get("/")
def list_tenants(
    user_id: str = Depends(get_current_user_id),
    eng: ORMMultitenantEngine = Depends(_engine),
) -> Any:
    # Only tenants the caller owns or belongs to — never the whole table.
    return {"tenants": eng.list_tenants_visible_to(user_id)}


@router.get("/{tenant_id}")
def get_tenant(
    tenant_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMMultitenantEngine = Depends(_engine),
) -> Any:
    return _authorize_tenant(eng, tenant_id, user_id)


@router.patch("/{tenant_id}")
def update_tenant(
    tenant_id: str,
    req: UpdateTenantRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMMultitenantEngine = Depends(_engine),
) -> Any:
    _authorize_tenant(eng, tenant_id, user_id, require_admin=True)
    updates = {k: v for k, v in req.model_dump().items() if v is not None}
    tenant = eng.update_tenant(tenant_id, updates)
    if tenant is None:
        raise HTTPException(404, "Tenant not found")
    return tenant


@router.delete("/{tenant_id}")
def delete_tenant(
    tenant_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMMultitenantEngine = Depends(_engine),
) -> Any:
    _authorize_tenant(eng, tenant_id, user_id, require_admin=True)
    if not eng.delete_tenant(tenant_id):
        raise HTTPException(404, "Tenant not found")
    return {"deleted": True}


@router.post("/{tenant_id}/members")
def add_member(
    tenant_id: str,
    req: AddMemberRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMMultitenantEngine = Depends(_engine),
) -> Any:
    _authorize_tenant(eng, tenant_id, user_id, require_admin=True)
    return eng.add_member(tenant_id, req.user_id, req.role)


@router.get("/{tenant_id}/members")
def list_members(
    tenant_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMMultitenantEngine = Depends(_engine),
) -> Any:
    _authorize_tenant(eng, tenant_id, user_id)
    return {"members": eng.list_members(tenant_id)}


@router.delete("/{tenant_id}/members/{member_id}")
def remove_member(
    tenant_id: str,
    member_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMMultitenantEngine = Depends(_engine),
) -> Any:
    _authorize_tenant(eng, tenant_id, user_id, require_admin=True)
    if not eng.remove_member(tenant_id, member_id):
        raise HTTPException(404, "Member not found")
    return {"removed": True}


@router.patch("/{tenant_id}/members/{member_id}/role")
def update_role(
    tenant_id: str,
    member_id: str,
    role: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMMultitenantEngine = Depends(_engine),
) -> Any:
    _authorize_tenant(eng, tenant_id, user_id, require_admin=True)
    member = eng.update_member_role(tenant_id, member_id, role)
    if member is None:
        raise HTTPException(404, "Member not found")
    return {"user_id": member["user_id"], "role": member["role"]}


@router.get("/{tenant_id}/usage")
def get_usage(
    tenant_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMMultitenantEngine = Depends(_engine),
) -> Any:
    _authorize_tenant(eng, tenant_id, user_id)
    return _get_inmem().get_usage(tenant_id)


@router.post("/{tenant_id}/usage")
def record_usage(
    tenant_id: str,
    metric: str,
    value: float = 1.0,
    user_id: str = Depends(get_current_user_id),
    eng: ORMMultitenantEngine = Depends(_engine),
) -> Any:
    _authorize_tenant(eng, tenant_id, user_id, require_admin=True)
    return _get_inmem().record_usage(tenant_id, metric, value)


@router.get("/{tenant_id}/audit")
def audit_log(
    tenant_id: str,
    limit: int = 50,
    user_id: str = Depends(get_current_user_id),
    eng: ORMMultitenantEngine = Depends(_engine),
) -> Any:
    _authorize_tenant(eng, tenant_id, user_id)
    return {"entries": _get_inmem().get_audit_log(tenant_id, limit)}
