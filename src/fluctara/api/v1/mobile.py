# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mobile
"""REST endpoints for Native Mobile Platform."""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db

if TYPE_CHECKING:
    from fluctara.mobile.engine import MobileEngine
    from fluctara.mobile.orm_engine import ORMMobileEngine

router = APIRouter(prefix="/api/v1/mobile", tags=["mobile"])


_inmem: MobileEngine | None = None


def _get_inmem() -> MobileEngine:
    global _inmem
    if _inmem is None:
        from fluctara.mobile.engine import MobileEngine

        _inmem = MobileEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMMobileEngine:
    from fluctara.mobile.orm_engine import ORMMobileEngine

    return ORMMobileEngine(db=db)


class RegisterDeviceRequest(BaseModel):
    platform: str = "ios"
    device_info: dict[str, Any] = Field(default_factory=dict)


class UpdatePushTokenRequest(BaseModel):
    push_token: str


class QueueSyncRequest(BaseModel):
    device_id: str
    action: str = "create"
    resource_type: str
    resource_id: str
    payload: dict[str, Any] = Field(default_factory=dict)


class SyncBatchRequest(BaseModel):
    device_id: str
    items: list[dict[str, Any]]


class SendNotificationRequest(BaseModel):
    title: str
    body: str
    data: dict[str, Any] = Field(default_factory=dict)
    platforms: list[str] | None = None


class HealthKitAuthorizeRequest(BaseModel):
    types: list[str]


class HealthKitSyncRequest(BaseModel):
    session_data: dict[str, Any]


class GoogleFitConnectRequest(BaseModel):
    oauth_token: str


@router.post("/device/register")
def register_device(
    req: RegisterDeviceRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    try:
        dev = _get_inmem().register_device(user_id, req.platform, req.device_info)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    return asdict(dev)


@router.patch("/device/{device_id}/push-token")
def update_push_token(
    device_id: str,
    req: UpdatePushTokenRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    try:
        return _get_inmem().update_push_token(device_id, req.push_token, owner=user_id)
    except ValueError as e:
        raise HTTPException(404, str(e)) from None


@router.get("/device/user")
def get_user_devices(user_id: str = Depends(get_current_user_id)) -> Any:
    return {"devices": _get_inmem().get_user_devices(user_id)}


@router.post("/sync/queue")
def queue_sync_action(
    req: QueueSyncRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    try:
        item = _get_inmem().queue_sync_action(
            req.device_id,
            req.action,
            req.resource_type,
            req.resource_id,
            req.payload,
            owner=user_id,
        )
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    return asdict(item)


@router.post("/sync/batch")
def process_sync_batch(
    req: SyncBatchRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    try:
        results = _get_inmem().process_sync_batch(req.device_id, req.items, owner=user_id)
    except ValueError as e:
        raise HTTPException(404, str(e)) from None
    return {"results": results}


@router.get("/sync/status/{device_id}")
def get_sync_status(
    device_id: str,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    try:
        return _get_inmem().get_sync_status(device_id, owner=user_id)
    except ValueError as e:
        raise HTTPException(404, str(e)) from None


@router.post("/notifications/send")
def send_notification(
    req: SendNotificationRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    return _get_inmem().send_notification(user_id, req.title, req.body, req.data, req.platforms)


@router.post("/healthkit/authorize")
def healthkit_authorize(
    req: HealthKitAuthorizeRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    try:
        return _get_inmem().healthkit_authorize(user_id, req.types)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@router.post("/healthkit/sync")
def healthkit_sync(
    req: HealthKitSyncRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    return _get_inmem().healthkit_sync(user_id, req.session_data)


@router.post("/googlefit/connect")
def googlefit_connect(
    req: GoogleFitConnectRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    return _get_inmem().googlefit_connect(user_id, req.oauth_token)
