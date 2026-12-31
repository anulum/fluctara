# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multi-tenant Standalone Compatibility
"""Standalone-compatible /api/v3/tenant/* routes.

Mirrors the contract surface of CCW Standalone `add_phase52_endpoints.py`
— tenant CRUD, branding, members with role management, usage stats,
audit log, settings, custom domains, and tenant data export.

**Caveats (lead first):**
- Closed-form stub only — there is NO real multi-tenant isolation,
  NO real RBAC enforcement, NO real domain TLS provisioning, NO
  real white-label theme rendering. State lives in module-level
  dicts guarded by `threading.RLock` and resets on restart.
- Tier limits are enforced via simple integer thresholds; the
  standalone uses a `LicenseTier` system the compat shim does not
  implement.
- Each account keeps its latest 16 audit entries. A retired tenant
  takes its entries with it.
- Tests check ownership, linked record expiry and the simulated plan
  limits. Production branding and isolation lie outside these routes.

**Contract-locked American spellings:** the request field
`organization_name` and the JSON response keys `organizations` /
`organization_id` use American spelling because they MUST match
the standalone /api/v3/tenant contract exactly. Internal helpers
and prose comments use British (`organisation`).
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from enum import StrEnum
from threading import RLock
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from fluctara.api.retention import AccountHistory, AccountRecords, checked, keep_latest, owners_of
from fluctara.api.v1.deps import get_current_user_id, require_operator

router = APIRouter(prefix="/api/v3/tenant", tags=["multi-tenant"])

#: Why a usage figure is absent: nothing attributes the activity to a tenant.
USAGE_NOT_MEASURED = "not attributed to a tenant anywhere in this service"


# -----------------------------------------------------------------------------
# Enums — match standalone phase52_multitenant_engine + phase44_whitelabel_sdk
# -----------------------------------------------------------------------------


class LicenseTier(StrEnum):
    """Subscription tiers governing tenant member, session, and branding entitlements."""

    TRIAL = "trial"
    BASIC = "basic"
    PROFESSIONAL = "professional"
    ENTERPRISE = "enterprise"
    UNLIMITED = "unlimited"


class TenantStatus(StrEnum):
    """Operational lifecycle states of a multi-tenant organisation."""

    ACTIVE = "active"
    SUSPENDED = "suspended"
    TRIAL = "trial"
    EXPIRED = "expired"


class TenantRole(StrEnum):
    """Permitted member roles within a tenant organisation."""

    OWNER = "owner"
    ADMIN = "admin"
    CLINICIAN = "clinician"
    STAFF = "staff"


class ThemeMode(StrEnum):
    """Colour-scheme modes supported for tenant white-label branding."""

    LIGHT = "light"
    DARK = "dark"
    AUTO = "auto"


# -----------------------------------------------------------------------------
# Tier limits — concise representative thresholds
# -----------------------------------------------------------------------------

_TIER_LIMITS: dict[str, dict[str, int]] = {
    "trial": {
        "sessions": 50,
        "patients": 10,
        "api_calls": 1_000,
        "members": 2,
    },
    "basic": {
        "sessions": 500,
        "patients": 50,
        "api_calls": 10_000,
        "members": 5,
    },
    "professional": {
        "sessions": 5_000,
        "patients": 500,
        "api_calls": 100_000,
        "members": 25,
    },
    "enterprise": {
        "sessions": 50_000,
        "patients": 5_000,
        "api_calls": 1_000_000,
        "members": 250,
    },
    "unlimited": {
        "sessions": 999_999,
        "patients": 999_999,
        "api_calls": 999_999,
        "members": 999_999,
    },
}

# Tiers that allow custom branding
_BRANDING_ALLOWED: set[str] = {"professional", "enterprise", "unlimited"}


# -----------------------------------------------------------------------------
# In-memory state
# -----------------------------------------------------------------------------

_LOCK = RLock()
_tenants: dict[str, dict[str, Any]] = {}
_branding: dict[str, dict[str, Any]] = {}
_settings: dict[str, dict[str, Any]] = {}
_domains: dict[str, dict[str, None]] = {}
_audit_log: AccountHistory[dict[str, Any]] = AccountHistory()


def _remove_tenant_data(tenant_id: str, user_id: str) -> int:
    """Remove the dependent data when a tenant expires or its owner is erased."""
    removed = int(_branding.pop(tenant_id, None) is not None)
    removed += int(_settings.pop(tenant_id, None) is not None)
    removed += len(_domains.pop(tenant_id, {}))
    removed += _members.discard(user_id, lambda m: m["tenant_id"] == tenant_id)
    return removed + _audit_log.discard(user_id, lambda e: e["tenant_id"] == tenant_id)


_owners = owners_of(_tenants, _remove_tenant_data)
_members: AccountRecords[str, dict[str, Any]] = AccountRecords(
    lambda _, member: _owners[member["tenant_id"]]
)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _parse_enum(value: str, enum_cls: type[StrEnum], field_name: str) -> Any:
    try:
        return enum_cls(value)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid {field_name}: {value}") from exc


def _owned_tenant(tenant_id: str, user_id: str) -> dict[str, Any]:
    """Return the tenant only when ``user_id`` is its owner.

    A tenant owned by another account is treated exactly like a missing one
    (404 ``Tenant not found``) so a caller cannot probe which tenant ids exist.
    """
    tenant = _tenants.get(tenant_id)
    if tenant is None or _owners.get(tenant_id) != user_id:
        raise HTTPException(404, "Tenant not found")
    return tenant


def _audit(tenant_id: str, action: str, details: dict[str, Any]) -> None:
    """Validate and retain an audit entry for the tenant's owning account."""
    entry = checked(
        {
            "id": f"aud_{uuid.uuid4().hex[:12]}",
            "tenant_id": tenant_id,
            "action": action,
            "details": details,
            "timestamp": _now_iso(),
        }
    )
    _audit_log.append(_owners[tenant_id], entry)


_DOMAIN_RE = re.compile(
    r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$"
)


def _normalise_domain(raw: str) -> str:
    normalised = raw.strip().lower().rstrip(".")
    if not normalised or len(normalised) > 253 or not _DOMAIN_RE.fullmatch(normalised):
        raise HTTPException(400, "Invalid domain name")
    return normalised


# -----------------------------------------------------------------------------
# Request models
# -----------------------------------------------------------------------------


class CreateTenantRequest(BaseModel):
    """Request payload for creating a new caller-owned tenant organisation."""

    name: str = Field(..., min_length=2, max_length=200)
    contact_email: str = Field(..., min_length=3)
    tier: str = "professional"
    org_type: str = "clinic"


class UpdateTenantRequest(BaseModel):
    """Request payload for updating a tenant's display name or URL slug."""

    name: str | None = None
    slug: str | None = None


class SuspendTenantRequest(BaseModel):
    """Request payload carrying an optional reason for suspending a tenant."""

    reason: str = ""


class UpdateBrandingRequest(BaseModel):
    """Request payload for configuring a tenant's white-label theme and styling."""

    organization_name: str = Field(..., min_length=1)
    logo_url: str | None = None
    favicon_url: str | None = None
    primary_color: str = "#3b82f6"
    secondary_color: str = "#8b5cf6"
    accent_color: str = "#22c55e"
    background_color: str = "#0f172a"
    text_color: str = "#e2e8f0"
    font_family: str = "Inter, system-ui, sans-serif"
    border_radius: str = "8px"
    custom_css: str | None = None
    theme_mode: str = "dark"


class AddMemberRequest(BaseModel):
    """Request payload for adding a member with an assigned role to an owned tenant."""

    email: str = Field(..., min_length=3)
    display_name: str = Field(..., min_length=1)
    role: str = "staff"


class UpdateMemberRoleRequest(BaseModel):
    """Request payload for changing an existing tenant member's role."""

    role: str


class UpdateSettingsRequest(BaseModel):
    """Request payload replacing a tenant's key-value settings mapping."""

    settings: dict[str, Any]


class AddDomainRequest(BaseModel):
    """Request payload for registering a custom DNS hostname on a tenant."""

    domain: str = Field(..., min_length=3, max_length=253)


# -----------------------------------------------------------------------------
# Status
# -----------------------------------------------------------------------------


@router.get("/status")
def get_tenant_status(_operator: str = Depends(require_operator)) -> dict[str, Any]:
    """Report tenants and members across the platform; operators only.

    A tenant count is platform state: how many organisations exist and how many people
    they hold is nobody's business but the operator's.
    """
    with _LOCK:
        return {
            "status": "healthy",
            "engine": "Multi-tenant Platform",
            "version": "1.0.0",
            "total_tenants": len(_tenants),
            "active_tenants": sum(
                1 for t in _tenants.values() if t["status"] == TenantStatus.ACTIVE.value
            ),
            "total_members": len(_members),
            "supported_tiers": list(_TIER_LIMITS.keys()),
        }


# -----------------------------------------------------------------------------
# Tenant CRUD
# -----------------------------------------------------------------------------


def _build_tenant_record(request: CreateTenantRequest, tier: LicenseTier) -> dict[str, Any]:
    tenant_id = f"tnt_{uuid.uuid4().hex[:12]}"
    return {
        "id": tenant_id,
        "name": request.name,
        "slug": request.name.lower().replace(" ", "-")[:60],
        "contact_email": request.contact_email,
        "tier": tier.value,
        "org_type": request.org_type,
        "status": TenantStatus.ACTIVE.value,
        "license_id": f"lic_{uuid.uuid4().hex[:12]}",
        "created_at": _now_iso(),
    }


@router.post("/tenants")
def create_tenant(
    request: CreateTenantRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Create an active tenant owned by the authenticated caller and log an audit entry."""
    tier = _parse_enum(request.tier, LicenseTier, "tier")
    record = checked(_build_tenant_record(request, tier))
    with _LOCK:
        _tenants[record["id"]] = record
        _owners[record["id"]] = user_id
        _settings[record["id"]] = {}
        _domains[record["id"]] = {}
        _audit(record["id"], "tenant.created", {"tier": tier.value})
    return {"status": "created", "tenant": dict(record)}


@router.get("/tenants")
def list_tenants(
    status: str | None = Query(None),
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """List caller-owned tenants with optional status filtering and pagination."""
    st = _parse_enum(status, TenantStatus, "status").value if status else None
    with _LOCK:
        items = [
            dict(t)
            for t in _tenants.values()
            if _owners.get(t["id"]) == user_id and (st is None or t["status"] == st)
        ]
    page = items[offset : offset + limit]
    return {"count": len(page), "tenants": page}


@router.get("/tenants/{tenant_id}")
def get_tenant(
    tenant_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return an owned tenant record, or 404 when missing or owned by another account."""
    with _LOCK:
        return dict(_owned_tenant(tenant_id, user_id))


@router.put("/tenants/{tenant_id}")
def update_tenant(
    tenant_id: str,
    request: UpdateTenantRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Update mutable metadata fields on an owned tenant and record an audit entry."""
    updates = request.model_dump(exclude_none=True)
    with _LOCK:
        tenant = _owned_tenant(tenant_id, user_id)
        tenant = checked({**tenant, **updates})
        _audit(tenant_id, "tenant.updated", updates)
        _tenants[tenant_id] = tenant
        _owners[tenant_id] = user_id
    return {"status": "updated", "tenant": dict(tenant)}


@router.post("/tenants/{tenant_id}/suspend")
def suspend_tenant(
    tenant_id: str,
    request: SuspendTenantRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Transition an owned active tenant to ``suspended`` and record the suspension reason."""
    with _LOCK:
        tenant = _tenants.get(tenant_id)
        # A tenant the caller does not own is indistinguishable from a missing
        # one here (both the conflated 400), so ownership is not disclosed.
        if (
            tenant is None
            or _owners.get(tenant_id) != user_id
            or tenant["status"] == TenantStatus.SUSPENDED.value
        ):
            raise HTTPException(400, "Cannot suspend tenant")
        updated = checked({**tenant, "status": TenantStatus.SUSPENDED.value})
        _audit(tenant_id, "tenant.suspended", {"reason": request.reason})
        _tenants[tenant_id] = updated
        _owners[tenant_id] = user_id
    return {"status": "suspended"}


@router.post("/tenants/{tenant_id}/reactivate")
def reactivate_tenant(
    tenant_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Transition an owned non-active tenant back to ``active`` and record an audit entry."""
    with _LOCK:
        tenant = _tenants.get(tenant_id)
        if (
            tenant is None
            or _owners.get(tenant_id) != user_id
            or tenant["status"] == TenantStatus.ACTIVE.value
        ):
            raise HTTPException(400, "Cannot reactivate tenant")
        _audit(tenant_id, "tenant.reactivated", {})
        tenant["status"] = TenantStatus.ACTIVE.value
        _owners[tenant_id] = user_id
    return {"status": "reactivated"}


# -----------------------------------------------------------------------------
# Branding
# -----------------------------------------------------------------------------


@router.put("/tenants/{tenant_id}/branding")
def update_branding(
    tenant_id: str,
    request: UpdateBrandingRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Update white-label branding for an owned tenant whose tier permits custom branding."""
    _parse_enum(request.theme_mode, ThemeMode, "theme_mode")
    with _LOCK:
        tenant = _owned_tenant(tenant_id, user_id)
        if tenant["tier"] not in _BRANDING_ALLOWED:
            raise HTTPException(
                400,
                "Branding update failed (tier may not allow custom branding)",
            )
        _branding[tenant_id] = checked(request.model_dump())
        _audit(tenant_id, "branding.updated", {})
    return {"status": "updated"}


@router.get("/tenants/{tenant_id}/branding")
def get_branding(
    tenant_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the stored branding configuration for an owned tenant, or ``None`` if unset."""
    with _LOCK:
        _owned_tenant(tenant_id, user_id)
        branding = _branding.get(tenant_id)
    return {"branding": dict(branding) if branding is not None else None}


# -----------------------------------------------------------------------------
# Members
# -----------------------------------------------------------------------------


@router.post("/tenants/{tenant_id}/members")
def add_member(
    tenant_id: str,
    request: AddMemberRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Add a member to an owned tenant within its subscription tier member limit."""
    role = _parse_enum(request.role, TenantRole, "role")
    with _LOCK:
        tenant = _owned_tenant(tenant_id, user_id)
        owned = [m for m in _members.values_for(user_id) if m["tenant_id"] == tenant_id]
        max_members = _TIER_LIMITS[tenant["tier"]]["members"]
        if len(owned) >= max_members:
            raise HTTPException(400, "Cannot add member (limit reached)")
        member_id = f"mem_{uuid.uuid4().hex[:12]}"
        record = {
            "id": member_id,
            "tenant_id": tenant_id,
            "email": request.email,
            "display_name": request.display_name,
            "role": role.value,
            "added_at": _now_iso(),
        }
        _members[member_id] = checked(record)
        _audit(tenant_id, "member.added", {"member_id": member_id, "role": role.value})
    return {"status": "added", "member": dict(record)}


@router.get("/tenants/{tenant_id}/members")
def list_members(
    tenant_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """List every member currently belonging to an owned tenant."""
    with _LOCK:
        _owned_tenant(tenant_id, user_id)
        items = [dict(m) for m in _members.values_for(user_id) if m["tenant_id"] == tenant_id]
    return {"count": len(items), "members": items}


@router.put("/tenants/{tenant_id}/members/{member_id}/role")
def update_member_role(
    tenant_id: str,
    member_id: str,
    request: UpdateMemberRoleRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Update the role assigned to a member of an owned tenant and record an audit entry."""
    role = _parse_enum(request.role, TenantRole, "role")
    with _LOCK:
        _owned_tenant(tenant_id, user_id)
        member = _members.get(member_id)
        if member is None or member["tenant_id"] != tenant_id:
            raise HTTPException(404, "Member not found")
        _members[member_id] = checked({**member, "role": role.value})
        _audit(tenant_id, "member.role_updated", {"member_id": member_id, "role": role.value})
    return {"status": "updated"}


@router.delete("/tenants/{tenant_id}/members/{member_id}")
def remove_member(
    tenant_id: str,
    member_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Remove a member from an owned tenant and record an audit entry."""
    with _LOCK:
        _owned_tenant(tenant_id, user_id)
        member = _members.get(member_id)
        if member is None or member["tenant_id"] != tenant_id:
            raise HTTPException(404, "Member not found")
        del _members[member_id]
        _audit(tenant_id, "member.removed", {"member_id": member_id})
    return {"status": "removed"}


# -----------------------------------------------------------------------------
# Usage / audit / settings / domains / export
# -----------------------------------------------------------------------------


@router.get("/tenants/{tenant_id}/usage")
def get_usage(
    tenant_id: str,
    period: str | None = Query(None),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the tenant's counted usage against its tier limits.

    Only the member count is counted here. Sessions, patients and API calls are not attributed
    to a tenant anywhere in this service, so they are named as not measured rather than
    answered with a zero a reader would take for a measurement.
    """
    with _LOCK:
        tenant = _owned_tenant(tenant_id, user_id)
        member_count = sum(1 for m in _members.values_for(user_id) if m["tenant_id"] == tenant_id)
    limits = dict(_TIER_LIMITS[tenant["tier"]])
    return {
        "usage": {
            "members": member_count,
            "period": period or "current_month",
        },
        "not_measured": {key: USAGE_NOT_MEASURED for key in ("sessions", "patients", "api_calls")},
        "limits": limits,
    }


@router.get("/tenants/{tenant_id}/audit")
def get_audit_log(
    tenant_id: str,
    action: str | None = Query(None),
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=1000),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return paginated audit log entries for an owned tenant, optionally filtered by action."""
    with _LOCK:
        _owned_tenant(tenant_id, user_id)
        entries = [
            dict(e)
            for e in _audit_log.for_account(user_id)
            if e["tenant_id"] == tenant_id and (action is None or e["action"] == action)
        ]
    page = entries[offset : offset + limit]
    return {"count": len(page), "entries": page}


@router.get("/tenants/{tenant_id}/settings")
def get_settings(
    tenant_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the current settings mapping for an owned tenant."""
    with _LOCK:
        _owned_tenant(tenant_id, user_id)
        return {"settings": dict(_settings.get(tenant_id, {}))}


@router.put("/tenants/{tenant_id}/settings")
def update_settings(
    tenant_id: str,
    request: UpdateSettingsRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Replace the settings mapping of an owned tenant and record the changed keys."""
    with _LOCK:
        _owned_tenant(tenant_id, user_id)
        settings = checked(dict(request.settings))
        _audit(tenant_id, "settings.updated", {"keys": list(settings)})
        _settings[tenant_id] = settings
    return {"status": "updated"}


@router.post("/tenants/{tenant_id}/domains")
def add_domain(
    tenant_id: str,
    request: AddDomainRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Canonicalise, validate, and register a globally unique custom DNS domain on a tenant."""
    domain = _normalise_domain(request.domain)
    with _LOCK:
        _owned_tenant(tenant_id, user_id)
        # Check for duplicate across all tenants using the canonical lowercase hostname.
        for tid, domains in _domains.items():
            if domain in domains and tid != tenant_id:
                raise HTTPException(
                    400,
                    "Domain already registered or tenant not found",
                )
        if domain in _domains[tenant_id]:
            raise HTTPException(400, "Domain already registered or tenant not found")
        keep_latest(_domains[tenant_id], domain, None)
        _audit(tenant_id, "domain.added", {"domain": domain})
    return {"status": "added", "domain": domain}


@router.delete("/tenants/{tenant_id}/domains/{domain}")
def remove_domain(
    tenant_id: str,
    domain: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Remove a registered custom domain (matched case-insensitively) from an owned tenant."""
    normalised = domain.strip().lower().rstrip(".")
    with _LOCK:
        _owned_tenant(tenant_id, user_id)
        if normalised not in _domains[tenant_id]:
            raise HTTPException(404, "Domain not found on this tenant")
        del _domains[tenant_id][normalised]
        _audit(tenant_id, "domain.removed", {"domain": normalised})
    return {"status": "removed"}


@router.post("/tenants/{tenant_id}/export")
def export_tenant_data(
    tenant_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Export all tenant metadata, branding, members, settings, domains, and audit records."""
    with _LOCK:
        tenant = _owned_tenant(tenant_id, user_id)
        members = [dict(m) for m in _members.values_for(user_id) if m["tenant_id"] == tenant_id]
        settings = dict(_settings.get(tenant_id, {}))
        domains = list(_domains[tenant_id])
        branding = _branding.get(tenant_id)
        audit_entries = [
            dict(e) for e in _audit_log.for_account(user_id) if e["tenant_id"] == tenant_id
        ]
    return {
        "tenant": dict(tenant),
        "branding": dict(branding) if branding is not None else None,
        "members": members,
        "settings": settings,
        "domains": domains,
        "audit_log": audit_entries,
        "exported_at": _now_iso(),
    }


def erase_user_data(user_id: str) -> int:
    """Erase ``user_id``'s owned tenants, branding, members, settings, domains, and audit."""
    removed = 0
    with _LOCK:
        for tenant_id in _owners.keys_for(user_id):
            del _owners[tenant_id]
            removed += int(_tenants.pop(tenant_id, None) is not None)
            removed += _remove_tenant_data(tenant_id, user_id)
    return removed
