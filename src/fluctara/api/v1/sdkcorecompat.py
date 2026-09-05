# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SDK Partner Program Standalone Compatibility (Batch E Phase 3)
"""Standalone-compatible /api/v3/sdk-core/* routes (Phase 29).

Mirrors the contract surface of CCW Standalone
`add_phase26_30_endpoints.py phase29_router` — partner registration,
approval, tier upgrade, branding, API key lifecycle, usage tracking,
billing invoices, widget catalogue, embed code, React usage example.

**Caveats (lead first):**
- Closed-form stub only — NO real partner billing, NO real API key
  authentication, NO real CDN/embed delivery. State lives in
  module-level dicts guarded by `threading.RLock` and resets on
  restart.
- Partner approval flag is a simple boolean toggle; the standalone
  has a more sophisticated approval workflow.
- Generated API keys are random hex strings stored in plaintext;
  production deployments must NOT trust these for authentication.
- Invoice generation uses a simple linear revenue-share calculation
  (70/30 partner/CCW); standalone billing is more nuanced.
- Embed code and React usage examples are static templates with
  variable substitution — no real bundler, no minification.
- Tests verify SHAPE only — they do NOT verify SDK runtime behaviour.

**Authorisation (lead first):**
Every ``/api/v3/sdk-core/*`` route is behind the global ``AuthMiddleware``
(the prefix is not exempt), so ``request.state.user_id`` — the platform
account driving the partner programme — is always populated. The partner
is the tenant root: ``register_partner`` stamps the caller as its
``owner`` and every child (API key, usage record, invoice) is owned
transitively through its ``partner_id``. Each partner / key / usage /
billing route resolves ownership and returns an indistinguishable 404 for
a resource the caller does not own, so no tenant can approve, upgrade,
re-brand, mint keys against, revoke, pollute, or read another tenant's
partner. ``/status`` is scoped to the caller's own partners.
``apikey/validate`` stays a pure capability check (the raw ``sk_`` secret
is the credential); ``embed-code`` and ``react-usage`` are static
templates over caller-supplied values and hold no state. The ``owner``
field lives only in ``_partners`` and is never serialised, so the wire
shape is byte-identical.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from threading import RLock
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v3/sdk-core", tags=["sdk-partner-program"])


# -----------------------------------------------------------------------------
# Enums — match standalone phase29_sdk_partner_program
# -----------------------------------------------------------------------------


class PartnerTier(StrEnum):
    STARTER = "starter"
    GROWTH = "growth"
    SCALE = "scale"
    ENTERPRISE = "enterprise"


# -----------------------------------------------------------------------------
# Tier catalogue — concise representative thresholds
# -----------------------------------------------------------------------------

_TIER_LIMITS: dict[str, dict[str, int]] = {
    "starter": {"sessions_per_month": 1_000, "api_keys": 2, "rate_per_hour": 100},
    "growth": {"sessions_per_month": 10_000, "api_keys": 10, "rate_per_hour": 1_000},
    "scale": {"sessions_per_month": 100_000, "api_keys": 50, "rate_per_hour": 10_000},
    "enterprise": {
        "sessions_per_month": 999_999,
        "api_keys": 999,
        "rate_per_hour": 100_000,
    },
}

_WIDGET_TYPES: list[dict[str, Any]] = [
    {"id": "audio_player", "name": "Audio Player", "category": "playback"},
    {"id": "session_timer", "name": "Session Timer", "category": "session"},
    {
        "id": "biometric_dashboard",
        "name": "Biometric Dashboard",
        "category": "monitoring",
    },
    {"id": "protocol_picker", "name": "Protocol Picker", "category": "selection"},
    {"id": "coherence_meter", "name": "Coherence Meter", "category": "monitoring"},
]


# -----------------------------------------------------------------------------
# In-memory state
# -----------------------------------------------------------------------------

_LOCK = RLock()
_partners: dict[str, dict[str, Any]] = {}
_api_keys: dict[str, dict[str, Any]] = {}
_key_secret_index: dict[str, str] = {}
_usage_records: list[dict[str, Any]] = []
_invoices: dict[str, dict[str, Any]] = {}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _now() -> datetime:
    return datetime.now(UTC)


def _parse_tier(value: str) -> PartnerTier:
    try:
        return PartnerTier(value)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid tier: {value}") from exc


def _require_partner(partner_id: str, owner: str) -> dict[str, Any]:
    partner = _partners.get(partner_id)
    if partner is None or partner["owner"] != owner:
        raise HTTPException(404, "Partner not found")
    return partner


def _require_key(key_id: str, owner: str) -> dict[str, Any]:
    # A key is owned by whoever owns its partner (the tenant root). Keys are
    # only minted for an existing partner and partners are never deleted, so
    # the partner lookup always resolves.
    key = _api_keys.get(key_id)
    if key is None or _partners[key["partner_id"]]["owner"] != owner:
        raise HTTPException(404, "API key not found")
    return key


# -----------------------------------------------------------------------------
# Request models
# -----------------------------------------------------------------------------


class PartnerRegisterRequest(BaseModel):
    company_name: str = Field(..., min_length=1, max_length=200)
    contact_email: str = Field(..., min_length=3)
    website: str = Field(..., min_length=1)
    use_case: str = Field(..., min_length=1)
    tier: str = "starter"


class PartnerUpgradeRequest(BaseModel):
    tier: str


class BrandingRequest(BaseModel):
    branding: dict[str, Any]


class APIKeyCreateRequest(BaseModel):
    partner_id: str
    name: str = Field(..., min_length=1, max_length=200)
    scopes: list[str] = Field(default_factory=lambda: ["read"])
    allowed_origins: list[str] | None = None
    expires_days: int | None = Field(None, ge=1, le=3650)


class APIKeyValidateRequest(BaseModel):
    api_key: str = Field(..., min_length=1)


class UsageRecordRequest(BaseModel):
    partner_id: str
    api_key_id: str
    endpoint: str = Field(..., min_length=1)
    response_time_ms: int = Field(0, ge=0)
    status_code: int = Field(200, ge=100, le=599)
    session_id: str | None = None


class InvoiceRequest(BaseModel):
    period_start: str
    period_end: str


class EmbedCodeRequest(BaseModel):
    partner_id: str
    api_key: str
    widget_type: str
    config: dict[str, Any] = Field(default_factory=dict)


# -----------------------------------------------------------------------------
# Status
# -----------------------------------------------------------------------------


@router.get("/status")
def sdk_status(http_request: Request) -> dict[str, Any]:
    owner: str = http_request.state.user_id
    with _LOCK:
        own_partners = [p for p in _partners.values() if p["owner"] == owner]
        own_ids = {p["partner_id"] for p in own_partners}
        return {
            "status": "operational",
            "engine": "SDK Partner Program",
            "version": "1.0.0",
            "total_partners": len(own_partners),
            "approved_partners": sum(1 for p in own_partners if p["is_approved"]),
            "total_api_keys": sum(1 for k in _api_keys.values() if k["partner_id"] in own_ids),
            "supported_tiers": [t.value for t in PartnerTier],
            "tier_scope": "legacy_sdk_partners",
            "runtime_mode": "compatibility_only",
            "grants_personal_membership": False,
        }


# -----------------------------------------------------------------------------
# Partners
# -----------------------------------------------------------------------------


@router.post("/partner/register")
def register_partner(request: PartnerRegisterRequest, http_request: Request) -> dict[str, Any]:
    tier = _parse_tier(request.tier)
    owner: str = http_request.state.user_id
    partner_id = f"prt_{uuid.uuid4().hex[:12]}"
    record: dict[str, Any] = {
        "partner_id": partner_id,
        "company_name": request.company_name,
        "contact_email": request.contact_email,
        "website": request.website,
        "use_case": request.use_case,
        "tier": tier.value,
        "is_approved": False,
        "branding": {},
        "created_at": _now_iso(),
        "owner": owner,
    }
    with _LOCK:
        _partners[partner_id] = record
    return {
        "partner_id": partner_id,
        "company_name": request.company_name,
        "tier": tier.value,
        "is_approved": False,
    }


@router.post("/partner/{partner_id}/approve")
def approve_partner(partner_id: str, http_request: Request) -> dict[str, Any]:
    owner: str = http_request.state.user_id
    with _LOCK:
        partner = _require_partner(partner_id, owner)
        partner["is_approved"] = True
        partner["approved_at"] = _now_iso()
    return {"success": True}


@router.post("/partner/{partner_id}/upgrade")
def upgrade_partner(
    partner_id: str, request: PartnerUpgradeRequest, http_request: Request
) -> dict[str, Any]:
    tier = _parse_tier(request.tier)
    owner: str = http_request.state.user_id
    with _LOCK:
        partner = _require_partner(partner_id, owner)
        partner["tier"] = tier.value
    return {"success": True}


@router.post("/partner/{partner_id}/branding")
def update_partner_branding(
    partner_id: str, request: BrandingRequest, http_request: Request
) -> dict[str, Any]:
    owner: str = http_request.state.user_id
    with _LOCK:
        partner = _require_partner(partner_id, owner)
        partner["branding"] = dict(request.branding)
    return {"success": True}


# -----------------------------------------------------------------------------
# API keys
# -----------------------------------------------------------------------------


def _build_api_key_record(request: APIKeyCreateRequest, raw_key: str) -> dict[str, Any]:
    key_id = f"key_{uuid.uuid4().hex[:12]}"
    expires_at: str | None = None
    if request.expires_days is not None:
        expires_at = (_now() + timedelta(days=request.expires_days)).isoformat()
    return {
        "key_id": key_id,
        "partner_id": request.partner_id,
        "name": request.name,
        "key_prefix": raw_key[:8],
        "scopes": list(request.scopes),
        "allowed_origins": list(request.allowed_origins or []),
        "expires_at": expires_at,
        "revoked": False,
        "created_at": _now_iso(),
    }


@router.post("/apikey/create")
def create_api_key(request: APIKeyCreateRequest, http_request: Request) -> dict[str, Any]:
    owner: str = http_request.state.user_id
    with _LOCK:
        partner = _require_partner(request.partner_id, owner)
        owned = sum(
            1
            for k in _api_keys.values()
            if k["partner_id"] == request.partner_id and not k["revoked"]
        )
        max_keys = _TIER_LIMITS[partner["tier"]]["api_keys"]
        if owned >= max_keys:
            raise HTTPException(400, "API key limit reached for tier")
        raw_key = f"sk_{secrets.token_hex(20)}"
        record = _build_api_key_record(request, raw_key)
        _api_keys[record["key_id"]] = record
        _key_secret_index[raw_key] = record["key_id"]
    return {
        "key_id": record["key_id"],
        "api_key": raw_key,
        "scopes": record["scopes"],
        "expires_at": record["expires_at"],
        "warning": "Save this key now — it will not be shown again.",
    }


@router.post("/apikey/validate")
def validate_api_key(request: APIKeyValidateRequest) -> dict[str, Any]:
    with _LOCK:
        key_id = _key_secret_index.get(request.api_key)
        if key_id is None:
            return {"valid": False}
        key = _api_keys[key_id]
        if key["revoked"]:
            return {"valid": False}
        if key["expires_at"] is not None and datetime.fromisoformat(key["expires_at"]) < _now():
            return {"valid": False}
    return {
        "valid": True,
        "partner_id": key["partner_id"],
        "scopes": list(key["scopes"]),
    }


@router.post("/apikey/{key_id}/revoke")
def revoke_api_key(key_id: str, http_request: Request) -> dict[str, Any]:
    owner: str = http_request.state.user_id
    with _LOCK:
        key = _require_key(key_id, owner)
        key["revoked"] = True
    return {"success": True}


@router.get("/partner/{partner_id}/keys")
def list_partner_keys(partner_id: str, http_request: Request) -> dict[str, Any]:
    owner: str = http_request.state.user_id
    with _LOCK:
        _require_partner(partner_id, owner)
        keys = [
            {
                "key_id": k["key_id"],
                "name": k["name"],
                "key_prefix": k["key_prefix"],
                "scopes": list(k["scopes"]),
                "revoked": k["revoked"],
                "expires_at": k["expires_at"],
                "created_at": k["created_at"],
            }
            for k in _api_keys.values()
            if k["partner_id"] == partner_id
        ]
    return {"keys": keys}


# -----------------------------------------------------------------------------
# Usage and billing
# -----------------------------------------------------------------------------


@router.post("/usage/record")
def record_usage(request: UsageRecordRequest, http_request: Request) -> dict[str, Any]:
    owner: str = http_request.state.user_id
    with _LOCK:
        _require_partner(request.partner_id, owner)
        if request.api_key_id not in _api_keys:
            raise HTTPException(404, "API key not found")
        record_id = f"usg_{uuid.uuid4().hex[:12]}"
        _usage_records.append(
            {
                "record_id": record_id,
                "partner_id": request.partner_id,
                "api_key_id": request.api_key_id,
                "endpoint": request.endpoint,
                "response_time_ms": request.response_time_ms,
                "status_code": request.status_code,
                "session_id": request.session_id,
                "timestamp": _now_iso(),
            }
        )
    return {"record_id": record_id}


@router.get("/usage/{partner_id}/stats")
def get_usage_stats(
    partner_id: str, http_request: Request, days: int = Query(30, ge=1, le=365)
) -> dict[str, Any]:
    owner: str = http_request.state.user_id
    cutoff = _now() - timedelta(days=days)
    with _LOCK:
        _require_partner(partner_id, owner)
        recent = [
            r
            for r in _usage_records
            if r["partner_id"] == partner_id and datetime.fromisoformat(r["timestamp"]) >= cutoff
        ]
    total = len(recent)
    error_count = sum(1 for r in recent if r["status_code"] >= 400)
    avg_response_time = (
        round(sum(r["response_time_ms"] for r in recent) / total, 2) if total else 0.0
    )
    return {
        "partner_id": partner_id,
        "period_days": days,
        "total_requests": total,
        "error_count": error_count,
        "error_rate_percent": round(error_count / total * 100.0, 2) if total else 0.0,
        "avg_response_time_ms": avg_response_time,
    }


@router.post("/billing/{partner_id}/invoice")
def generate_invoice(
    partner_id: str, request: InvoiceRequest, http_request: Request
) -> dict[str, Any]:
    owner: str = http_request.state.user_id
    try:
        period_start = datetime.fromisoformat(request.period_start)
        period_end = datetime.fromisoformat(request.period_end)
    except ValueError as exc:
        raise HTTPException(400, "Invalid ISO date") from exc
    with _LOCK:
        _require_partner(partner_id, owner)
        relevant = [
            r
            for r in _usage_records
            if r["partner_id"] == partner_id
            and period_start <= datetime.fromisoformat(r["timestamp"]) <= period_end
        ]
        sessions = [r for r in relevant if r["session_id"] is not None]
        total_sessions = len(sessions)
        # Closed-form revenue: $0.10 per session, 70/30 partner/ccw share
        gross_revenue = round(total_sessions * 0.10, 2)
        partner_share = round(gross_revenue * 0.70, 2)
        ccw_share = round(gross_revenue - partner_share, 2)
        invoice_id = f"inv_{uuid.uuid4().hex[:12]}"
        invoice = {
            "invoice_id": invoice_id,
            "partner_id": partner_id,
            "period_start": request.period_start,
            "period_end": request.period_end,
            "total_sessions": total_sessions,
            "gross_revenue": gross_revenue,
            "partner_share": partner_share,
            "ccw_share": ccw_share,
            "generated_at": _now_iso(),
        }
        _invoices[invoice_id] = invoice
    return {
        "invoice_id": invoice_id,
        "total_sessions": total_sessions,
        "gross_revenue": gross_revenue,
        "partner_share": partner_share,
        "ccw_share": ccw_share,
    }


# -----------------------------------------------------------------------------
# Widgets / embed / docs
# -----------------------------------------------------------------------------


@router.get("/widgets")
def list_widgets() -> dict[str, Any]:
    return {"widgets": list(_WIDGET_TYPES)}


@router.post("/embed-code")
def generate_embed_code(request: EmbedCodeRequest) -> dict[str, Any]:
    valid_widget_ids = {w["id"] for w in _WIDGET_TYPES}
    if request.widget_type not in valid_widget_ids:
        raise HTTPException(400, f"Invalid widget_type: {request.widget_type}")
    code = (
        f'<script src="https://cdn.ccw.app/sdk/v1/{request.widget_type}.js"'
        f' data-partner="{request.partner_id}"'
        f' data-api-key="{request.api_key}"></script>'
    )
    return {"embed_code": code, "widget_type": request.widget_type}


@router.get("/react-usage")
def get_react_usage(widget: str = Query("audio_player")) -> dict[str, Any]:
    valid_widget_ids = {w["id"] for w in _WIDGET_TYPES}
    if widget not in valid_widget_ids:
        raise HTTPException(400, f"Invalid widget: {widget}")
    code = (
        f"import {{ {widget.title().replace('_', '')} }} from '@ccw/react';\n"
        f"<{widget.title().replace('_', '')} apiKey={{process.env.CCW_API_KEY}} />"
    )
    return {"code": code, "widget": widget}
