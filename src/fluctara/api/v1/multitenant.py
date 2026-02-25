# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for multi-tenant management."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fluctara.multitenant.engine import MultitenantEngine

router = APIRouter(prefix="/api/v1/tenants", tags=["tenants"])

_engine: MultitenantEngine | None = None


def _lazy() -> MultitenantEngine:
    global _engine
    if _engine is None:
        _engine = MultitenantEngine()
    return _engine


class CreateTenantRequest(BaseModel):
    name: str
    slug: str
    plan: str = "free"
    owner_user_id: str = ""


class UpdateTenantRequest(BaseModel):
    name: str | None = None
    plan: str | None = None
    branding: dict | None = None
    custom_domain: str | None = None


class AddMemberRequest(BaseModel):
    user_id: str
    role: str = "member"


@router.post("/")
def create_tenant(req: CreateTenantRequest):
    t = _lazy().create_tenant(req.name, req.slug, req.plan, req.owner_user_id)
    return asdict(t)


@router.get("/")
def list_tenants():
    return {"tenants": _lazy().list_tenants()}


@router.get("/{tenant_id}")
def get_tenant(tenant_id: str):
    t = _lazy().get_tenant(tenant_id)
    if not t:
        raise HTTPException(404, "Tenant not found")
    return t


@router.patch("/{tenant_id}")
def update_tenant(tenant_id: str, req: UpdateTenantRequest):
    t = _lazy().update_tenant(tenant_id, req.name, req.plan, req.branding, req.custom_domain)
    if not t:
        raise HTTPException(404, "Tenant not found")
    return asdict(t)


@router.delete("/{tenant_id}")
def delete_tenant(tenant_id: str):
    ok = _lazy().delete_tenant(tenant_id)
    if not ok:
        raise HTTPException(404, "Tenant not found")
    return {"deleted": True}


@router.post("/{tenant_id}/members")
def add_member(tenant_id: str, req: AddMemberRequest):
    m = _lazy().add_member(tenant_id, req.user_id, req.role)
    if not m:
        raise HTTPException(404, "Tenant not found")
    return asdict(m)


@router.get("/{tenant_id}/members")
def list_members(tenant_id: str):
    return {"members": _lazy().list_members(tenant_id)}


@router.delete("/{tenant_id}/members/{user_id}")
def remove_member(tenant_id: str, user_id: str):
    ok = _lazy().remove_member(tenant_id, user_id)
    if not ok:
        raise HTTPException(404, "Member not found")
    return {"removed": True}


@router.patch("/{tenant_id}/members/{user_id}/role")
def update_role(tenant_id: str, user_id: str, role: str):
    m = _lazy().update_member_role(tenant_id, user_id, role)
    if not m:
        raise HTTPException(404, "Member not found")
    return asdict(m)


@router.get("/{tenant_id}/usage")
def get_usage(tenant_id: str):
    return _lazy().get_usage(tenant_id)


@router.post("/{tenant_id}/usage")
def record_usage(tenant_id: str, metric: str, value: float = 1.0):
    return _lazy().record_usage(tenant_id, metric, value)


@router.get("/{tenant_id}/audit")
def audit_log(tenant_id: str, limit: int = 50):
    return {"entries": _lazy().get_audit_log(tenant_id, limit)}
