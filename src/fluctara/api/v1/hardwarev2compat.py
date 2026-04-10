# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Hardware-v2 Standalone Compatibility (Phase 24)
"""Standalone-compatible /api/v3/hardware-v2/* routes.

These delegate to the existing HardwareV2Engine but expose the exact path
shape the standalone client expects (/api/v3/hardware-v2 prefix, /connect
without /providers/, DELETE for disconnect, root /status).
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fluctara.hardwarev2.engine import HardwareV2Engine

router = APIRouter(prefix="/api/v3/hardware-v2", tags=["hardware-v2"])

_inmem: HardwareV2Engine | None = None


def _get_engine() -> HardwareV2Engine:
    global _inmem
    if _inmem is None:
        _inmem = HardwareV2Engine()
    return _inmem


class ConnectRequest(BaseModel):
    provider: str
    user_id: str = "default"
    access_token: str
    refresh_token: str | None = None


class ComplicationRequest(BaseModel):
    user_id: str = "default"
    complication_type: str = "hrv_gauge"
    data_source: str = "oura"


class StandaloneSessionRequest(BaseModel):
    user_id: str = "default"
    device_type: str = "polar_h10"
    config: dict[str, Any] = Field(default_factory=dict)


@router.get("/providers")
def list_providers() -> dict[str, Any]:
    return {"providers": _get_engine().list_providers()}


@router.post("/connect")
def connect(req: ConnectRequest) -> dict[str, Any]:
    try:
        conn = _get_engine().connect(req.provider, req.user_id, req.access_token, req.refresh_token)
    except ValueError as exc:
        raise HTTPException(404, str(exc)) from None
    return asdict(conn)


@router.delete("/disconnect/{provider}")
def disconnect(provider: str, user_id: str = "default") -> dict[str, Any]:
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
def get_provider_status(provider: str, user_id: str = "default") -> dict[str, Any]:
    return _get_engine().get_status(provider, user_id)


@router.get("/oura/readiness")
def oura_readiness(user_id: str = "default") -> dict[str, Any]:
    try:
        return _get_engine().get_oura_readiness(user_id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from None


@router.get("/whoop/recovery")
def whoop_recovery(user_id: str = "default") -> dict[str, Any]:
    try:
        return _get_engine().get_whoop_recovery(user_id)
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from None


@router.post("/apple-watch/complication")
def configure_complication(req: ComplicationRequest) -> dict[str, Any]:
    try:
        return _get_engine().configure_complication(
            req.user_id, req.complication_type, req.data_source
        )
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.post("/standalone-session")
def start_standalone_session(req: StandaloneSessionRequest) -> dict[str, Any]:
    return _get_engine().start_standalone_session(req.user_id, req.device_type, req.config)


@router.get("/standalone-session/{session_id}")
def get_session(session_id: str) -> dict[str, Any]:
    session = _get_engine().get_session(session_id)
    if session is None:
        raise HTTPException(404, "Session not found")
    return session
