# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mobile
"""REST endpoints for Native Mobile Platform.

Persistence
-----------
Device registrations, offline sync queues, HealthKit authorisations and
Google Fit connections are ORM-backed (``GenericStore``, engine ``"mobile"``):
every route resolves a request-scoped ``MobileSuite`` behind
``Depends(get_db)``, so a registered device survives restarts. The suite
import stays deferred to the first request via a lazy import inside the
dependency, so importing this route module is cheap. The former module-global
in-memory suite is gone.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict
from typing import TYPE_CHECKING, Any, TypeVar

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import get_db

if TYPE_CHECKING:
    from fluctara.mobile.suite import MobileSuite

router = APIRouter(prefix="/api/v1/mobile", tags=["mobile"])

_T = TypeVar("_T")


def _suite(db: Session = Depends(get_db)) -> MobileSuite:
    """Request-scoped ORM-backed mobile suite (import deferred to first call)."""
    from fluctara.mobile.suite import MobileSuite

    return MobileSuite(db=db)


def _guard(call: Callable[[], _T], *, status_code: int) -> _T:
    """Translate authored ``MobileError`` refusals into an HTTP error."""
    from fluctara.mobile.suite import MobileError

    try:
        return call()
    except MobileError as exc:
        raise HTTPException(status_code, exc.detail) from None


class RegisterDeviceRequest(BaseModel):
    """Request body for registering a client mobile device."""

    platform: str = "ios"
    device_info: dict[str, Any] = Field(default_factory=dict)


class UpdatePushTokenRequest(BaseModel):
    """Request body for updating a device's push notification token."""

    push_token: str


class QueueSyncRequest(BaseModel):
    """Request body for enqueueing an offline synchronisation mutation."""

    device_id: str
    action: str = "create"
    resource_type: str
    resource_id: str
    payload: dict[str, Any] = Field(default_factory=dict)


class SyncBatchRequest(BaseModel):
    """Request body for reconciling a batch of offline sync items."""

    device_id: str
    items: list[dict[str, Any]]


class SendNotificationRequest(BaseModel):
    """Request body for sending a push notification across user devices."""

    title: str
    body: str
    data: dict[str, Any] = Field(default_factory=dict)
    platforms: list[str] | None = None


class HealthKitAuthorizeRequest(BaseModel):
    """Request body for authorising one or more Apple HealthKit types."""

    types: list[str]


class HealthKitSyncRequest(BaseModel):
    """Request body for syncing HealthKit session metrics."""

    session_data: dict[str, Any]


class GoogleFitConnectRequest(BaseModel):
    """Request body for recording a Google Fit OAuth connection."""

    oauth_token: str


@router.post("/device/register")
def register_device(
    req: RegisterDeviceRequest,
    user_id: str = Depends(get_current_user_id),
    suite: MobileSuite = Depends(_suite),
) -> Any:
    """Register a mobile device owned by the authenticated caller."""
    dev = _guard(
        lambda: suite.register_device(user_id, req.platform, req.device_info),
        status_code=400,
    )
    return asdict(dev)


@router.patch("/device/{device_id}/push-token")
def update_push_token(
    device_id: str,
    req: UpdatePushTokenRequest,
    user_id: str = Depends(get_current_user_id),
    suite: MobileSuite = Depends(_suite),
) -> Any:
    """Update the push notification token on a caller-owned device."""
    return _guard(
        lambda: suite.update_push_token(device_id, req.push_token, owner=user_id),
        status_code=404,
    )


@router.get("/device/user")
def get_user_devices(
    user_id: str = Depends(get_current_user_id),
    suite: MobileSuite = Depends(_suite),
) -> Any:
    """Return all registered mobile devices belonging to the caller."""
    return {"devices": suite.get_user_devices(user_id)}


@router.post("/sync/queue")
def queue_sync_action(
    req: QueueSyncRequest,
    user_id: str = Depends(get_current_user_id),
    suite: MobileSuite = Depends(_suite),
) -> Any:
    """Append an offline sync action to a caller-owned device queue."""
    item = _guard(
        lambda: suite.queue_sync_action(
            req.device_id,
            req.action,
            req.resource_type,
            req.resource_id,
            req.payload,
            owner=user_id,
        ),
        status_code=400,
    )
    return asdict(item)


@router.post("/sync/batch")
def process_sync_batch(
    req: SyncBatchRequest,
    user_id: str = Depends(get_current_user_id),
    suite: MobileSuite = Depends(_suite),
) -> Any:
    """Process a batch of offline mutations for a caller-owned device."""
    results = _guard(
        lambda: suite.process_sync_batch(req.device_id, req.items, owner=user_id),
        status_code=404,
    )
    return {"results": results}


@router.get("/sync/status/{device_id}")
def get_sync_status(
    device_id: str,
    user_id: str = Depends(get_current_user_id),
    suite: MobileSuite = Depends(_suite),
) -> Any:
    """Return offline sync queue counts for a caller-owned device."""
    return _guard(lambda: suite.get_sync_status(device_id, owner=user_id), status_code=404)


@router.post("/notifications/send")
def send_notification(
    req: SendNotificationRequest,
    user_id: str = Depends(get_current_user_id),
    suite: MobileSuite = Depends(_suite),
) -> Any:
    """Dispatch a simulated push notification across the caller's devices."""
    return _guard(
        lambda: suite.send_notification(user_id, req.title, req.body, req.data, req.platforms),
        status_code=400,
    )


@router.post("/healthkit/authorize")
def healthkit_authorize(
    req: HealthKitAuthorizeRequest,
    user_id: str = Depends(get_current_user_id),
    suite: MobileSuite = Depends(_suite),
) -> Any:
    """Authorise HealthKit metric categories for the authenticated caller."""
    return _guard(lambda: suite.healthkit_authorize(user_id, req.types), status_code=400)


@router.post("/healthkit/sync")
def healthkit_sync(
    req: HealthKitSyncRequest,
    user_id: str = Depends(get_current_user_id),
    suite: MobileSuite = Depends(_suite),
) -> Any:
    """Sync caller-submitted HealthKit fields filtered to authorised types."""
    return suite.healthkit_sync(user_id, req.session_data)


@router.post("/googlefit/connect")
def googlefit_connect(
    req: GoogleFitConnectRequest,
    user_id: str = Depends(get_current_user_id),
    suite: MobileSuite = Depends(_suite),
) -> Any:
    """Connect Google Fit for the authenticated caller using a masked token."""
    return _guard(lambda: suite.googlefit_connect(user_id, req.oauth_token), status_code=400)
