# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Integration Hub Standalone Compatibility (Batch E Phase 1)
"""Standalone-compatible Phase 50 Integration Hub gap-fill routes.

Closes Batch E Phase 1 hub-family parity gaps from
`add_phase47_50_endpoints.py`. The full hub family (partners, webhooks,
usage, rate-limit, registration) is the responsibility of a future
`integrationhubcompat.py` in Phase 2/3 — this module only exposes the
gap-fill routes the parity audit reports as missing:

* `/api/v4/documentation`           — get_api_documentation()
* `/api/v4/sandbox`                 — POST create sandbox session
* `/api/v4/sandbox/{id}/{resource}` — GET mock-data lookup
* `/api/v4/templates`               — GET catalogue (filtered)
* `/api/v4/templates/{template_id}` — GET single template
* `/api/v4/webhook-events`          — GET supported event catalogue
* `/api/v3/hub/status`              — GET status alias

**Caveats (lead first):**
- Closed-form stubs. Sandbox sessions, templates, and the webhook
  catalogue are deterministic in-memory data — NOT a real partner
  integration backend.
- Tests verify SHAPE only (keys, types, status codes), not partner
  workflow correctness or production telemetry.
- In-memory state with `threading.RLock`; resets on restart.
- No rate-limiting, no API-key validation, no audit log.
- No real OAuth, no real webhook signing, no real partner billing.
- Full hub partner-management surface (~9 more routes) deferred to
  Phase 2/3.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from threading import RLock
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from fluctara.api.v1.partnerscompat import PARTNER_RATE_LIMITS

router_v4 = APIRouter(prefix="/api/v4", tags=["integration-hub"])
router_v3_hub = APIRouter(prefix="/api/v3/hub", tags=["integration-hub"])


# -----------------------------------------------------------------------------
# Catalogues — match standalone phase50_integration_hub.py shapes
# -----------------------------------------------------------------------------

_INTEGRATION_TYPES: list[str] = [
    "api",
    "webhook",
    "sdk",
    "embed",
    "oauth",
    "data_sync",
]

_WEBHOOK_EVENTS: list[str] = [
    "session.started",
    "session.completed",
    "session.cancelled",
    "user.registered",
    "subscription.created",
    "subscription.cancelled",
    "biometric.alert",
    "goal.achieved",
    "insight.generated",
]

_SANDBOX_MOCK_DATA: dict[str, list[dict[str, Any]]] = {
    "users": [
        {"id": "test_user_1", "name": "Test User 1"},
        {"id": "test_user_2", "name": "Test User 2"},
    ],
    "sessions": [
        {"id": "test_session_1", "protocol": "focus", "duration": 30},
        {"id": "test_session_2", "protocol": "sleep", "duration": 45},
    ],
    "presets": [
        {"id": "preset_1", "name": "Morning Focus"},
        {"id": "preset_2", "name": "Evening Relaxation"},
    ],
}

_TEMPLATES: dict[str, dict[str, Any]] = {
    "quickstart": {
        "template_id": "quickstart",
        "name": "Quick Start (JavaScript)",
        "description": "Get started with the CCW JavaScript client in five minutes.",
        "integration_type": "api",
        "category": "Getting Started",
        "code_samples": {
            "javascript": "import { CCW } from '@ccw/api-client';",
            "curl": "curl -H 'Authorization: Bearer KEY' https://api.ccw.app/v4/sessions",
        },
        "documentation_url": "/docs/quickstart",
        "required_scopes": ["sessions:write"],
    },
    "webhook-integration": {
        "template_id": "webhook-integration",
        "name": "Webhook Integration",
        "description": "Receive real-time events via webhooks.",
        "integration_type": "webhook",
        "category": "Events",
        "code_samples": {
            "javascript": "app.post('/webhooks/ccw', handler);",
            "python": "@app.route('/webhooks/ccw', methods=['POST'])",
        },
        "documentation_url": "/docs/webhooks",
        "required_scopes": ["webhooks:configure"],
    },
    "embed-player": {
        "template_id": "embed-player",
        "name": "Embedded Player Widget",
        "description": "Embed the CCW player in your application.",
        "integration_type": "embed",
        "category": "Widgets",
        "code_samples": {
            "html": "<div id='ccw-player'></div>",
            "react": "import { CCWPlayer } from '@ccw/react-embed';",
        },
        "documentation_url": "/docs/embed",
        "required_scopes": ["sessions:read"],
    },
    "oauth-integration": {
        "template_id": "oauth-integration",
        "name": "OAuth 2.0 Integration",
        "description": "Authorise users via OAuth 2.0.",
        "integration_type": "oauth",
        "category": "Authentication",
        "code_samples": {
            "python": "oauth = OAuth2Session(client_id, redirect_uri=callback)",
        },
        "documentation_url": "/docs/oauth",
        "required_scopes": ["users:read"],
    },
    "data-sync": {
        "template_id": "data-sync",
        "name": "Data Sync Pipeline",
        "description": "Bulk export sessions and biometrics on a schedule.",
        "integration_type": "data_sync",
        "category": "Data",
        "code_samples": {
            "python": "client.exports.create(format='json')",
        },
        "documentation_url": "/docs/data-sync",
        "required_scopes": ["sessions:read", "export:data"],
    },
}


# -----------------------------------------------------------------------------
# In-memory state
# -----------------------------------------------------------------------------

_LOCK = RLock()
_INITIALISED_AT: datetime = datetime.now(UTC)
_sandboxes: dict[str, dict[str, Any]] = {}


def _now() -> datetime:
    return datetime.now(UTC)


def _filter_templates(
    category: str | None,
    integration_type: str | None,
) -> list[dict[str, Any]]:
    items = list(_TEMPLATES.values())
    if category is not None:
        items = [t for t in items if t["category"] == category]
    if integration_type is not None:
        items = [t for t in items if t["integration_type"] == integration_type]
    return items


# -----------------------------------------------------------------------------
# Routes — /api/v4/...
# -----------------------------------------------------------------------------


@router_v4.get("/documentation")
def get_documentation(request: Request) -> dict[str, Any]:
    """Describe this server's compatibility hub and its distinct partner limits.

    Parameters
    ----------
    request : Request
        Current request supplies the deployed origin instead of a legacy hostname.

    Returns
    -------
    dict
        Route metadata and partner catalogue; compatibility keys confer neither
        platform authentication nor personal membership.
    """
    return {
        "base_url": str(request.base_url).rstrip("/"),
        "runtime_mode": "compatibility_only",
        "current_version": "v4",
        "versions_available": ["v1", "v2", "v3", "v4"],
        "authentication": {
            "type": "Bearer Token",
            "header": "Authorization: Bearer YOUR_ACCESS_TOKEN",
            "compatibility_keys_authenticate": False,
        },
        "rate_limiting": {
            "header": "X-RateLimit-Remaining",
            "tier_scope": "legacy_partners",
            "grants_personal_membership": False,
            "tiers": {tier: f"{limit:,}/hour" for tier, limit in PARTNER_RATE_LIMITS.items()},
        },
        "endpoints_summary": {
            "/sessions": "Session management",
            "/presets": "Preset library",
            "/biometrics": "Biometric data",
            "/analytics": "Analytics and insights",
            "/content": "Content library",
            "/webhooks": "Webhook configuration",
        },
        "sdks": {
            "javascript": "@ccw/api-client",
            "python": "ccw-python",
            "swift": "CCWSwift",
            "kotlin": "ccw-android",
        },
    }


@router_v4.post("/sandbox")
def create_sandbox(partner_id: str = Query(...)) -> dict[str, Any]:
    session_id = str(uuid.uuid4())
    expires_at = _now() + timedelta(hours=24)
    with _LOCK:
        _sandboxes[session_id] = {
            "session_id": session_id,
            "partner_id": partner_id,
            "created_at": _now().isoformat(),
            "expires_at": expires_at.isoformat(),
            "mock_data": _SANDBOX_MOCK_DATA,
            "requests_made": 0,
        }
    return {
        "session_id": session_id,
        "expires_at": expires_at.isoformat(),
        "mock_data_available": list(_SANDBOX_MOCK_DATA.keys()),
    }


@router_v4.get("/sandbox/{session_id}/{resource}")
def get_sandbox_data(session_id: str, resource: str) -> dict[str, Any]:
    with _LOCK:
        session = _sandboxes.get(session_id)
        if session is None:
            raise HTTPException(404, "Session expired or resource not found")
        if datetime.fromisoformat(session["expires_at"]) < _now():
            raise HTTPException(404, "Session expired or resource not found")
        data = session["mock_data"].get(resource)
        if data is None:
            raise HTTPException(404, "Session expired or resource not found")
        session["requests_made"] += 1
    return {"resource": resource, "data": data}


@router_v4.get("/templates")
def get_templates(
    category: str | None = Query(None),
    integration_type: str | None = Query(None),
) -> dict[str, Any]:
    if integration_type is not None and integration_type not in _INTEGRATION_TYPES:
        raise HTTPException(400, f"Invalid integration_type: {integration_type}")
    return {"templates": _filter_templates(category, integration_type)}


@router_v4.get("/templates/{template_id}")
def get_template(template_id: str) -> dict[str, Any]:
    template = _TEMPLATES.get(template_id)
    if template is None:
        raise HTTPException(404, "Template not found")
    return dict(template)


@router_v4.get("/webhook-events")
def get_webhook_events() -> dict[str, Any]:
    return {"events": list(_WEBHOOK_EVENTS)}


# -----------------------------------------------------------------------------
# Routes — /api/v3/hub/...
# -----------------------------------------------------------------------------


@router_v3_hub.get("/status")
def hub_status_v3() -> dict[str, Any]:
    with _LOCK:
        sandbox_count = len(_sandboxes)
    return {
        "status": "healthy",
        "engine": "Integration Hub",
        "version": "1.0.0",
        "api_version": "v4",
        "total_partners": 0,
        "active_partners": 0,
        "total_templates": len(_TEMPLATES),
        "total_sandboxes": sandbox_count,
        "partner_tiers": list(PARTNER_RATE_LIMITS),
        "webhook_events": list(_WEBHOOK_EVENTS),
        "integration_types": list(_INTEGRATION_TYPES),
        "initialized_at": _INITIALISED_AT.isoformat(),
    }
