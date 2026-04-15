# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Integration Hub Partners Standalone Compatibility (Batch E Phase 2)
"""Standalone-compatible /api/v4/partners/* routes (Phase 50 partners).

Mirrors the partner-management surface of CCW Standalone
`add_phase47_50_endpoints.py router_hub` — register, get, tier
update, key regeneration, webhook configure/history, usage, and
rate-limit check.

This module is the Phase 2 partner-management surface for the same
Phase 50 Integration Hub family that `hubcompat.py` covered for
sandbox/templates/documentation/webhook-events. Both modules share
the catalogue of partner tiers and webhook events conceptually but
do NOT share state — each is self-contained.

**Caveats (lead first):**
- Closed-form stubs only — there is NO real partner billing, NO real
  API key issuance backend, NO real webhook delivery, NO real
  rate-limit enforcement. State lives in module-level dicts guarded
  by `threading.RLock` and resets on restart.
- Newly-issued API keys are random hex strings stored in-memory; they
  are NOT cryptographically derived from any seed and are NOT
  validated by any middleware. Production deployments must NOT trust
  these keys for partner authentication.
- Webhook configuration is stored but no events are ever actually
  delivered — `/webhooks/history` always returns an empty list.
- Tests verify SHAPE only (key set, types, status codes, tier
  enforcement, 404 paths).
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime, timedelta
from threading import RLock
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v4/partners", tags=["integration-hub"])


# -----------------------------------------------------------------------------
# Catalogues — match standalone phase50_integration_hub.py shapes
# -----------------------------------------------------------------------------

_PARTNER_TIERS: dict[str, int] = {
    "sandbox": 100,
    "starter": 1_000,
    "growth": 5_000,
    "enterprise": 20_000,
    "strategic": 100_000,
}

_WEBHOOK_EVENTS: set[str] = {
    "session.started",
    "session.completed",
    "session.cancelled",
    "user.registered",
    "subscription.created",
    "subscription.cancelled",
    "biometric.alert",
    "goal.achieved",
    "insight.generated",
}


# -----------------------------------------------------------------------------
# In-memory state
# -----------------------------------------------------------------------------

_LOCK = RLock()
_partners: dict[str, dict[str, Any]] = {}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _generate_api_key() -> str:
    return f"pk_{secrets.token_hex(20)}"


def _require_partner(partner_id: str) -> dict[str, Any]:
    partner = _partners.get(partner_id)
    if partner is None:
        raise HTTPException(404, "Partner not found")
    return partner


def _record_usage(partner_id: str, endpoint: str, status_code: int = 200) -> None:
    partner = _require_partner(partner_id)
    usage_entry = {
        "timestamp": _now_iso(),
        "endpoint": endpoint,
        "status_code": status_code,
    }
    partner.setdefault("usage_log", []).append(usage_entry)


def _append_history(partner_id: str, event: str, detail: dict[str, Any]) -> None:
    partner = _require_partner(partner_id)
    history_entry = {
        "event_id": f"evt_{secrets.token_hex(6)}",
        "timestamp": _now_iso(),
        "event": event,
        "detail": detail,
    }
    partner.setdefault("webhook_history", []).insert(0, history_entry)


def _requests_within_window(partner: dict[str, Any], *, window_seconds: int) -> int:
    cutoff = datetime.now(UTC) - timedelta(seconds=window_seconds)
    return sum(
        1
        for entry in partner.get("usage_log", [])
        if datetime.fromisoformat(entry["timestamp"]) >= cutoff
    )


# -----------------------------------------------------------------------------
# Request models
# -----------------------------------------------------------------------------


class PartnerRegistrationRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    email: str = Field(..., min_length=3)
    company: str = Field(..., min_length=1, max_length=200)


class WebhookConfigRequest(BaseModel):
    url: str = Field(..., min_length=1)
    events: list[str] = Field(default_factory=list)


# -----------------------------------------------------------------------------
# Routes
# -----------------------------------------------------------------------------


@router.post("")
def register_partner(request: PartnerRegistrationRequest) -> dict[str, Any]:
    partner_id = f"prt_{secrets.token_hex(8)}"
    api_key = _generate_api_key()
    record = {
        "partner_id": partner_id,
        "name": request.name,
        "email": request.email,
        "company": request.company,
        "tier": "sandbox",
        "api_key": api_key,
        "rate_limit": _PARTNER_TIERS["sandbox"],
        "active": True,
        "created_at": _now_iso(),
        "webhook_url": None,
        "webhook_events": [],
        "usage_log": [],
        "webhook_history": [],
    }
    with _LOCK:
        _partners[partner_id] = record
        _record_usage(partner_id, "POST /api/v4/partners")
        _append_history(
            partner_id,
            "partner.registered",
            {
                "tier": "sandbox",
                "company": request.company,
            },
        )
    return {
        "partner_id": partner_id,
        "api_key": api_key,
        "tier": "sandbox",
        "rate_limit": _PARTNER_TIERS["sandbox"],
    }


@router.get("/{partner_id}")
def get_partner(partner_id: str) -> dict[str, Any]:
    with _LOCK:
        partner = _require_partner(partner_id)
        _record_usage(partner_id, f"GET /api/v4/partners/{partner_id}")
    return {
        "partner_id": partner["partner_id"],
        "name": partner["name"],
        "company": partner["company"],
        "tier": partner["tier"],
        "rate_limit": partner["rate_limit"],
        "active": partner["active"],
    }


@router.patch("/{partner_id}/tier")
def update_tier(partner_id: str, tier: str = Query(...)) -> dict[str, Any]:
    if tier not in _PARTNER_TIERS:
        raise HTTPException(400, "Invalid tier")
    with _LOCK:
        partner = _require_partner(partner_id)
        previous_tier = partner["tier"]
        partner["tier"] = tier
        partner["rate_limit"] = _PARTNER_TIERS[tier]
        _record_usage(partner_id, f"PATCH /api/v4/partners/{partner_id}/tier")
        _append_history(
            partner_id,
            "partner.tier.updated",
            {
                "from_tier": previous_tier,
                "to_tier": tier,
                "rate_limit": partner["rate_limit"],
            },
        )
    return {"updated": True, "tier": tier, "rate_limit": _PARTNER_TIERS[tier]}


@router.post("/{partner_id}/regenerate-key")
def regenerate_key(partner_id: str) -> dict[str, Any]:
    new_key = _generate_api_key()
    with _LOCK:
        partner = _require_partner(partner_id)
        partner["api_key"] = new_key
        _record_usage(partner_id, f"POST /api/v4/partners/{partner_id}/regenerate-key")
        _append_history(
            partner_id,
            "partner.api_key.rotated",
            {
                "key_prefix": new_key[:8],
            },
        )
    return {"regenerated": True, "api_key": new_key}


@router.post("/{partner_id}/webhooks")
def configure_webhooks(partner_id: str, request: WebhookConfigRequest) -> dict[str, Any]:
    valid_events = [e for e in request.events if e in _WEBHOOK_EVENTS]
    ignored_events = [e for e in request.events if e not in _WEBHOOK_EVENTS]
    with _LOCK:
        partner = _require_partner(partner_id)
        partner["webhook_url"] = request.url
        partner["webhook_events"] = valid_events
        _record_usage(partner_id, f"POST /api/v4/partners/{partner_id}/webhooks")
        _append_history(
            partner_id,
            "webhook.configured",
            {
                "url": request.url,
                "events": valid_events,
                "ignored_events": ignored_events,
            },
        )
    return {
        "configured": True,
        "url": request.url,
        "events": valid_events,
        "ignored_events": ignored_events,
    }


@router.get("/{partner_id}/webhooks/history")
def get_webhook_history(partner_id: str, limit: int = Query(50, ge=1, le=500)) -> dict[str, Any]:
    with _LOCK:
        partner = _require_partner(partner_id)
        history = list(partner.get("webhook_history", []))[:limit]
    return {"history": history, "limit": limit}


@router.get("/{partner_id}/usage")
def get_usage(partner_id: str, days: int = Query(30, ge=1, le=365)) -> dict[str, Any]:
    with _LOCK:
        partner = _require_partner(partner_id)
        cutoff = datetime.now(UTC) - timedelta(days=days)
        recent = [
            entry
            for entry in partner.get("usage_log", [])
            if datetime.fromisoformat(entry["timestamp"]) >= cutoff
        ]
    return {
        "partner_id": partner_id,
        "days": days,
        "total_requests": len(recent),
        "total_errors": sum(1 for entry in recent if entry["status_code"] >= 400),
        "rate_limit": partner["rate_limit"],
        "tier": partner["tier"],
    }


@router.get("/{partner_id}/rate-limit")
def check_rate_limit(partner_id: str) -> dict[str, Any]:
    with _LOCK:
        partner = _require_partner(partner_id)
        remaining = max(
            0,
            partner["rate_limit"] - _requests_within_window(partner, window_seconds=3600),
        )
    return {
        "partner_id": partner_id,
        "tier": partner["tier"],
        "rate_limit": partner["rate_limit"],
        "remaining": remaining,
        "window_seconds": 3600,
    }
