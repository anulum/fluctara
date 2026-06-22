# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multitenant
"""REST endpoints for multi-tenant management � ORM-backed."""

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

_inmem: MultitenantEngine | None = None


def _get_inmem() -> MultitenantEngine:
    global _inmem
    if _inmem is None:
        _inmem = MultitenantEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMMultitenantEngine:
    return ORMMultitenantEngine(db=db)


class CreateTenantRequest(BaseModel):
    name: str
    slug: str
    plan: str = "free"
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
def create_tenant(req: CreateTenantRequest, eng: ORMMultitenantEngine = Depends(_engine)) -> Any:
    return eng.create_tenant(req.name, req.owner_user_id or "system")


@router.get("/")
def list_tenants(eng: ORMMultitenantEngine = Depends(_engine)) -> Any:
    return {"tenants": eng.list_tenants()}


@router.get("/{tenant_id}")
def get_tenant(tenant_id: str, eng: ORMMultitenantEngine = Depends(_engine)) -> Any:
    t = eng.get_tenant(tenant_id)
    if not t:
        raise HTTPException(404, "Tenant not found")
    return t


@router.patch("/{tenant_id}")
def update_tenant(
    tenant_id: str,
    req: UpdateTenantRequest,
    eng: ORMMultitenantEngine = Depends(_engine),
) -> Any:
    t = eng.get_tenant(tenant_id)
    if not t:
        raise HTTPException(404, "Tenant not found")
    updates = {k: v for k, v in req.model_dump().items() if v is not None}
    t.update(updates)
    return t


@router.delete("/{tenant_id}")
def delete_tenant(tenant_id: str, eng: ORMMultitenantEngine = Depends(_engine)) -> Any:

    ok = eng._delete("tenant", tenant_id)
    if not ok:
        raise HTTPException(404, "Tenant not found")
    return {"deleted": True}


@router.post("/{tenant_id}/members")
def add_member(
    tenant_id: str,
    req: AddMemberRequest,
    eng: ORMMultitenantEngine = Depends(_engine),
) -> Any:
    t = eng.get_tenant(tenant_id)
    if not t:
        raise HTTPException(404, "Tenant not found")
    return eng.add_member(tenant_id, req.user_id, req.role)


@router.get("/{tenant_id}/members")
def list_members(tenant_id: str, eng: ORMMultitenantEngine = Depends(_engine)) -> Any:
    return {"members": eng.list_members(tenant_id)}


@router.delete("/{tenant_id}/members/{member_id}")
def remove_member(
    tenant_id: str, member_id: str, eng: ORMMultitenantEngine = Depends(_engine)
) -> Any:
    if not eng.remove_member(tenant_id, member_id):
        raise HTTPException(404, "Member not found")
    return {"removed": True}


@router.patch("/{tenant_id}/members/{member_id}/role")
def update_role(
    tenant_id: str,
    member_id: str,
    role: str,
    eng: ORMMultitenantEngine = Depends(_engine),
) -> Any:
    member = eng.update_member_role(tenant_id, member_id, role)
    if member is None:
        raise HTTPException(404, "Member not found")
    return {"user_id": member["user_id"], "role": member["role"]}


@router.get("/{tenant_id}/usage")
def get_usage(tenant_id: str) -> Any:
    return _get_inmem().get_usage(tenant_id)


@router.post("/{tenant_id}/usage")
def record_usage(tenant_id: str, metric: str, value: float = 1.0) -> Any:
    return _get_inmem().record_usage(tenant_id, metric, value)


@router.get("/{tenant_id}/audit")
def audit_log(tenant_id: str, limit: int = 50) -> Any:
    return {"entries": _get_inmem().get_audit_log(tenant_id, limit)}
