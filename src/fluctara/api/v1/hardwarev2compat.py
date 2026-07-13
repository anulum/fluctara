# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Hardware-v2 Standalone Compatibility (Phase 24)
"""Standalone-compatible /api/v3/hardware-v2/* routes.

These delegate to the existing WearableIntegrationSuite but expose the exact path
shape the standalone client expects (/api/v3/hardware-v2 prefix, /connect
without /providers/, DELETE for disconnect, root /status).

Authorisation: every per-user route derives the owner from the authenticated
token (``get_current_user_id``), never from the request body or query. A
client-supplied ``user_id`` is ignored, so one authenticated user cannot read
or mutate another user's wearable connections, provider readings, or sessions.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.hardwarev2.wearables import WearableIntegrationSuite

router = APIRouter(prefix="/api/v3/hardware-v2", tags=["hardware-v2"])

_inmem: WearableIntegrationSuite | None = None


def _get_engine() -> WearableIntegrationSuite:
    global _inmem
    if _inmem is None:
        _inmem = WearableIntegrationSuite()
    return _inmem


class ConnectRequest(BaseModel):
    provider: str
    access_token: str
    refresh_token: str | None = None


class ComplicationRequest(BaseModel):
    complication_type: str = "hrv_gauge"
    data_source: str = "oura"


class StandaloneSessionRequest(BaseModel):
    device_type: str = "polar_h10"
    config: dict[str, Any] = Field(default_factory=dict)


@router.get("/providers")
def list_providers() -> dict[str, Any]:
    return {"providers": _get_engine().list_providers()}


@router.post("/connect")
def connect(req: ConnectRequest, user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    try:
        conn = _get_engine().connect(req.provider, user_id, req.access_token, req.refresh_token)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from None
    return asdict(conn)


@router.delete("/disconnect/{provider}")
def disconnect(provider: str, user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    ok = _get_engine().disconnect(provider, user_id)
    if not ok:
        raise HTTPException(404, "Connection not found")
    return {"disconnected": True, "provider": provider}


@router.get("/status")
def get_root_status() -> dict[str, Any]:
    return {
        "service": "Hardware Integration v2",
        "phase": 24,
        "available": True,
        "providers": _get_engine().list_providers(),
    }


@router.get("/status/{provider}")
def get_provider_status(
    provider: str, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    return _get_engine().get_status(provider, user_id)


@router.get("/oura/readiness")
def oura_readiness(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    try:
        return _get_engine().get_oura_readiness(user_id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from None


@router.get("/whoop/recovery")
def whoop_recovery(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    try:
        return _get_engine().get_whoop_recovery(user_id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from None


@router.post("/apple-watch/complication")
def configure_complication(
    req: ComplicationRequest, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    try:
        return _get_engine().configure_complication(user_id, req.complication_type, req.data_source)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.post("/standalone-session")
def start_standalone_session(
    req: StandaloneSessionRequest, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    return _get_engine().start_standalone_session(user_id, req.device_type, req.config)


@router.get("/standalone-session/{session_id}")
def get_session(session_id: str, user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    session = _get_engine().get_session(session_id, user_id=user_id)
    if session is None:
        raise HTTPException(404, "Session not found")
    return session
