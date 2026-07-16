# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Hardwarev2
"""REST endpoints for Hardware Integration v2."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import get_db
from fluctara.hardwarev2.wearables import WearableIntegrationSuite

router = APIRouter(prefix="/api/v1/hardwarev2", tags=["hardwarev2"])


def _suite(db: Session = Depends(get_db)) -> WearableIntegrationSuite:
    """Request-scoped suite persisting through the request's database session.

    Shared by the v3 standalone-compat router, so both surfaces read and write
    the same wearable connection and session store.
    """
    return WearableIntegrationSuite(db=db)


class ConnectRequest(BaseModel):
    access_token: str
    refresh_token: str | None = None


class ComplicationRequest(BaseModel):
    complication_type: str = "hrv_gauge"
    data_source: str = "oura"


class StandaloneSessionRequest(BaseModel):
    device_type: str = "polar_h10"
    config: dict[str, Any] = Field(default_factory=dict)


@router.get("/providers")
def list_providers(suite: WearableIntegrationSuite = Depends(_suite)) -> Any:
    return {"providers": suite.list_providers()}


@router.post("/providers/{provider}/connect")
def connect(
    provider: str,
    req: ConnectRequest,
    user_id: str = Depends(get_current_user_id),
    suite: WearableIntegrationSuite = Depends(_suite),
) -> Any:
    try:
        conn = suite.connect(provider, user_id, req.access_token, req.refresh_token)
    except ValueError as e:
        raise HTTPException(404, str(e)) from None
    return asdict(conn)


@router.post("/providers/{provider}/disconnect")
def disconnect(
    provider: str,
    user_id: str = Depends(get_current_user_id),
    suite: WearableIntegrationSuite = Depends(_suite),
) -> Any:
    ok = suite.disconnect(provider, user_id)
    if not ok:
        raise HTTPException(404, "Connection not found")
    return {"disconnected": True, "provider": provider}


@router.get("/status/{provider}")
def get_status(
    provider: str,
    user_id: str = Depends(get_current_user_id),
    suite: WearableIntegrationSuite = Depends(_suite),
) -> Any:
    return suite.get_status(provider, user_id)


@router.get("/oura/readiness")
def oura_readiness(
    user_id: str = Depends(get_current_user_id),
    suite: WearableIntegrationSuite = Depends(_suite),
) -> Any:
    try:
        return suite.get_oura_readiness(user_id)
    except PermissionError as e:
        raise HTTPException(403, str(e)) from None


@router.get("/whoop/recovery")
def whoop_recovery(
    user_id: str = Depends(get_current_user_id),
    suite: WearableIntegrationSuite = Depends(_suite),
) -> Any:
    try:
        return suite.get_whoop_recovery(user_id)
    except PermissionError as e:
        raise HTTPException(403, str(e)) from None


@router.post("/apple-watch/complication")
def configure_complication(
    req: ComplicationRequest,
    user_id: str = Depends(get_current_user_id),
    suite: WearableIntegrationSuite = Depends(_suite),
) -> Any:
    try:
        return suite.configure_complication(user_id, req.complication_type, req.data_source)
    except PermissionError as e:
        raise HTTPException(403, str(e)) from None
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@router.post("/standalone-session")
def start_standalone_session(
    req: StandaloneSessionRequest,
    user_id: str = Depends(get_current_user_id),
    suite: WearableIntegrationSuite = Depends(_suite),
) -> Any:
    return suite.start_standalone_session(user_id, req.device_type, req.config)


@router.get("/standalone-session/{session_id}")
def get_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    suite: WearableIntegrationSuite = Depends(_suite),
) -> Any:
    session = suite.get_session(session_id, user_id=user_id)
    if session is None:
        raise HTTPException(404, "Session not found")
    return session
