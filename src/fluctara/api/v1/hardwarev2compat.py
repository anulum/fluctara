# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Hardware-v2 Standalone Compatibility
"""Standalone-compatible /api/v3/hardware-v2/* routes.

These delegate to the same ORM-backed WearableIntegrationSuite as the v1
router — one shared connection/session store, so a wearable paired through
either surface is visible on both — but expose the exact path shape the
standalone client expects (/api/v3/hardware-v2 prefix, /connect without
/providers/, DELETE for disconnect, root /status).

Authorisation: every per-user route derives the owner from the authenticated
token (``get_current_user_id``), never from the request body or query. A
client-supplied ``user_id`` is ignored, so one authenticated user cannot read
or mutate another user's wearable connections, provider readings, or sessions.

No provider integration stands behind either surface: connections, provider readings,
complications and standalone sessions answer 501 with what the operator would need.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.hardwarev2 import _suite
from fluctara.hardwarev2.wearables import WearableIntegrationSuite
from fluctara.refusals import refusal_detail

router = APIRouter(prefix="/api/v3/hardware-v2", tags=["hardware-v2"])


class ConnectRequest(BaseModel):
    """Provider and token fields; the connection is refused and the token is not stored."""

    provider: str
    access_token: str
    refresh_token: str | None = None


class ComplicationRequest(BaseModel):
    """Apple Watch complication fields; the type is validated before the refusal."""

    complication_type: str = "hrv_gauge"
    data_source: str = "oura"


class StandaloneSessionRequest(BaseModel):
    """Standalone session fields; the session is refused."""

    device_type: str = "polar_h10"
    config: dict[str, Any] = Field(default_factory=dict)


@router.get("/providers")
def list_providers(suite: WearableIntegrationSuite = Depends(_suite)) -> dict[str, Any]:
    """List the providers with their integration status and requirement."""
    return {"providers": suite.list_providers()}


@router.post("/connect")
def connect(
    req: ConnectRequest,
    user_id: str = Depends(get_current_user_id),
    suite: WearableIntegrationSuite = Depends(_suite),
) -> dict[str, Any]:
    """Refuse a provider connection with 501; an unknown provider is 404."""
    try:
        return suite.connect(req.provider, user_id, req.access_token, req.refresh_token)
    except ValueError as exc:
        raise HTTPException(404, refusal_detail(exc, "Invalid wearable configuration")) from None


@router.delete("/disconnect/{provider}")
def disconnect(
    provider: str,
    user_id: str = Depends(get_current_user_id),
    suite: WearableIntegrationSuite = Depends(_suite),
) -> dict[str, Any]:
    """Mark the caller's stored connection disconnected; none stored is 404."""
    ok = suite.disconnect(provider, user_id)
    if not ok:
        raise HTTPException(404, "Connection not found")
    return {"disconnected": True, "provider": provider}


@router.get("/status")
def get_root_status(suite: WearableIntegrationSuite = Depends(_suite)) -> dict[str, Any]:
    """Report that no provider integration is available, with the provider list."""
    return {
        "service": "Hardware Integration v2",
        "phase": 24,
        "available": False,
        "integration": "not_integrated",
        "providers": suite.list_providers(),
    }


@router.get("/status/{provider}")
def get_provider_status(
    provider: str,
    user_id: str = Depends(get_current_user_id),
    suite: WearableIntegrationSuite = Depends(_suite),
) -> dict[str, Any]:
    """Report the caller's stored connection and the provider's integration."""
    try:
        return suite.get_status(provider, user_id)
    except ValueError as exc:
        raise HTTPException(404, refusal_detail(exc, "Invalid wearable configuration")) from None


@router.get("/oura/readiness")
def oura_readiness(
    user_id: str = Depends(get_current_user_id),
    suite: WearableIntegrationSuite = Depends(_suite),
) -> dict[str, Any]:
    """Refuse Oura readiness with 501; no Oura data is read."""
    return suite.get_oura_readiness(user_id)


@router.get("/whoop/recovery")
def whoop_recovery(
    user_id: str = Depends(get_current_user_id),
    suite: WearableIntegrationSuite = Depends(_suite),
) -> dict[str, Any]:
    """Refuse WHOOP recovery with 501; no WHOOP data is read."""
    return suite.get_whoop_recovery(user_id)


@router.post("/apple-watch/complication")
def configure_complication(
    req: ComplicationRequest,
    user_id: str = Depends(get_current_user_id),
    suite: WearableIntegrationSuite = Depends(_suite),
) -> dict[str, Any]:
    """Refuse a complication with 501; an unknown complication type is 400."""
    try:
        return suite.configure_complication(user_id, req.complication_type, req.data_source)
    except ValueError as exc:
        raise HTTPException(400, refusal_detail(exc, "Invalid wearable configuration")) from None


@router.post("/standalone-session")
def start_standalone_session(
    req: StandaloneSessionRequest,
    user_id: str = Depends(get_current_user_id),
    suite: WearableIntegrationSuite = Depends(_suite),
) -> dict[str, Any]:
    """Refuse a standalone session with 501; nothing would record it."""
    return suite.start_standalone_session(user_id, req.device_type, req.config)


@router.get("/standalone-session/{session_id}")
def get_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    suite: WearableIntegrationSuite = Depends(_suite),
) -> dict[str, Any]:
    """Return a stored session of the caller; another's or a missing one is 404."""
    session = suite.get_session(session_id, user_id=user_id)
    if session is None:
        raise HTTPException(404, "Session not found")
    return session
