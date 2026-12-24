# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Apple Watch Compatibility Routes
"""Apple Watch compatibility routes under ``/api/v2/apple-watch``.

Watches, sessions and HealthKit samples belong to the bearer-token subject. A foreign or
unknown watch or session answers 404 as if it were missing. Heart rates and RR intervals
are biometric. Pushing HealthKit samples and starting a watch session need the explicit
``PUR-BIOMETRIC`` choice, and without it they answer 403 ``privacy_choice_required``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.api.v1.wearablescompat.common import _iso_date
from fluctara.devices.wearables_compat import get_wearables_compat_service
from fluctara.refusals import RequestRefusal, refusal_detail


def _require_biometric_choice(user_id: str) -> None:
    """Refuse heart-rate and RR readings without the explicit biometric choice.

    HealthKit samples and the watch sessions they feed are biometric (see
    :func:`require_biometric_choice`).
    """
    require_biometric_choice(user_id)


apple_watch_router = APIRouter(prefix="/api/v2/apple-watch", tags=["Apple Watch HRV"])


class DeviceRegistrationRequest(BaseModel):
    """Apple Watch identity reported by a companion app."""

    device_id: str | None = None
    name: str = "Apple Watch"
    model: str = "Unknown"
    os_version: str = "Unknown"


class WatchSessionRequest(BaseModel):
    """Start a watch recording session for one registered device."""

    device_id: str
    workout_type: str = "meditation"


class HealthKitSyncRequest(BaseModel):
    """Report retained HealthKit sample counts for a look-back window."""

    days_back: int = Field(7, ge=1, le=90)


class PushDataRequest(BaseModel):
    """HealthKit samples pushed by a companion app for one data type."""

    data_type: str
    samples: list[dict[str, Any]]


@apple_watch_router.get("/status")
def get_apple_watch_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Count only the caller's registered watches and streaming sessions."""
    return get_wearables_compat_service().apple_watch.status(user_id)


@apple_watch_router.post("/register")
def register_device(
    request: DeviceRegistrationRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Register a companion watch. A simulated device ID returns 409."""
    try:
        return get_wearables_compat_service().apple_watch.register_device(
            user_id, request.model_dump()
        )
    except RequestRefusal as exc:
        raise HTTPException(status_code=409, detail=exc.detail) from None


@apple_watch_router.post("/connect-simulated")
def connect_simulated_watch(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Connect or reuse the caller's simulated watch without changing companion devices."""
    return get_wearables_compat_service().apple_watch.connect_simulated(user_id)


@apple_watch_router.get("/devices")
def get_devices(user_id: str = Depends(get_current_user_id)) -> list[dict[str, Any]]:
    """List the caller's registered Apple Watches."""
    return get_wearables_compat_service().apple_watch.get_devices(user_id)


@apple_watch_router.post("/session/start")
def start_watch_session(
    request: WatchSessionRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Start a watch session; an unknown device is 404."""
    _require_biometric_choice(user_id)
    try:
        return get_wearables_compat_service().apple_watch.start_session(
            user_id,
            request.device_id,
            request.workout_type,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=404, detail=refusal_detail(exc, "Unknown Apple Watch device")
        ) from None


@apple_watch_router.post("/session/{session_id}/stop")
def stop_watch_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Stop one of the caller's watch sessions; another's is 404."""
    try:
        return get_wearables_compat_service().apple_watch.stop_session(user_id, session_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=404, detail=refusal_detail(exc, "Session not found")
        ) from None


@apple_watch_router.get("/session/{session_id}/state")
def get_watch_session_state(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return live metrics computed from samples pushed into the session."""
    try:
        return get_wearables_compat_service().apple_watch.get_session_state(user_id, session_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=404, detail=refusal_detail(exc, "Session not found")
        ) from None


@apple_watch_router.post("/healthkit/sync")
def sync_healthkit(
    request: HealthKitSyncRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Count the caller's samples in the returned rolling UTC interval, including both ends."""
    return get_wearables_compat_service().apple_watch.sync_healthkit(user_id, request.days_back)


@apple_watch_router.post("/healthkit/push")
def push_healthkit_data(
    request: PushDataRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Accept samples from a companion app. Invalid readings or timestamps return 400.

    Heart rate and RR timestamps use ISO 8601. Times without an offset mean UTC.
    """
    _require_biometric_choice(user_id)
    try:
        return get_wearables_compat_service().apple_watch.push_data(
            user_id,
            request.data_type,
            request.samples,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "Invalid Apple Watch request")
        ) from None


@apple_watch_router.get("/daily-summary")
def get_daily_summary(
    user_id: str = Depends(get_current_user_id),
    query_date: str | None = Query(None, alias="date"),
) -> dict[str, Any]:
    """Summarise one day of pushed HealthKit samples; without ``date``, the current UTC day.

    Offsets are converted to UTC before selecting the day. Missing times default to now.
    """
    try:
        parsed = _iso_date(query_date, "date") if query_date else datetime.now(UTC).date()
        return get_wearables_compat_service().apple_watch.daily_summary(user_id, parsed)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "Invalid Apple Watch request")
        ) from None
