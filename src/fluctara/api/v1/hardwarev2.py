# Fluctara Engine
# Copyright (c) 2023-2026 Miroslav Sotek. All rights reserved.
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for Hardware Integration v2."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fluctara.hardwarev2.engine import HardwareV2Engine

router = APIRouter(prefix="/api/v1/hardwarev2", tags=["hardwarev2"])

_engine: HardwareV2Engine | None = None


def _lazy() -> HardwareV2Engine:
    global _engine
    if _engine is None:
        _engine = HardwareV2Engine()
    return _engine


class ConnectRequest(BaseModel):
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
    config: dict = Field(default_factory=dict)


@router.get("/providers")
def list_providers():
    return {"providers": _lazy().list_providers()}


@router.post("/providers/{provider}/connect")
def connect(provider: str, req: ConnectRequest):
    try:
        conn = _lazy().connect(provider, req.user_id, req.access_token, req.refresh_token)
    except ValueError as e:
        raise HTTPException(404, str(e)) from None
    from dataclasses import asdict

    return asdict(conn)


@router.post("/providers/{provider}/disconnect")
def disconnect(provider: str, user_id: str = "default"):
    ok = _lazy().disconnect(provider, user_id)
    if not ok:
        raise HTTPException(404, "Connection not found")
    return {"disconnected": True, "provider": provider}


@router.get("/status/{provider}")
def get_status(provider: str, user_id: str = "default"):
    return _lazy().get_status(provider, user_id)


@router.get("/oura/readiness")
def oura_readiness(user_id: str = "default"):
    try:
        return _lazy().get_oura_readiness(user_id)
    except PermissionError as e:
        raise HTTPException(403, str(e)) from None


@router.get("/whoop/recovery")
def whoop_recovery(user_id: str = "default"):
    try:
        return _lazy().get_whoop_recovery(user_id)
    except PermissionError as e:
        raise HTTPException(403, str(e)) from None


@router.post("/apple-watch/complication")
def configure_complication(req: ComplicationRequest):
    try:
        return _lazy().configure_complication(req.user_id, req.complication_type, req.data_source)
    except PermissionError as e:
        raise HTTPException(403, str(e)) from None
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@router.post("/standalone-session")
def start_standalone_session(req: StandaloneSessionRequest):
    return _lazy().start_standalone_session(req.user_id, req.device_type, req.config)


@router.get("/standalone-session/{session_id}")
def get_session(session_id: str):
    session = _lazy().get_session(session_id)
    if session is None:
        raise HTTPException(404, "Session not found")
    return session
