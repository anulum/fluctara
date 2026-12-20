# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Huawei Health Compatibility Routes
"""Huawei Health compatibility routes under ``/api/v2/huawei``.

Sign-in is refused with 501 because no Huawei Health Kit partner approval is held. A
simulated connection belongs to the bearer-token subject. Its data routes answer 400
without one.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from fluctara.api.v1.deps import get_current_user_id
from fluctara.devices.wearables_compat import get_wearables_compat_service
from fluctara.refusals import refusal_detail

huawei_router = APIRouter(prefix="/api/v2/huawei", tags=["Huawei Health"])


class HuaweiConnectRequest(BaseModel):
    """Select the Huawei device type for a simulated connection."""

    device_type: str = "watch_gt4"


class HuaweiOAuthCallbackRequest(BaseModel):
    """Huawei OAuth callback fields; the exchange is not integrated."""

    code: str
    redirect_uri: str
    state: str


@huawei_router.get("/status")
def get_huawei_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return the Huawei bridge's supported devices and features."""
    return get_wearables_compat_service().huawei.status()


@huawei_router.post("/connect-simulated")
def connect_simulated_huawei(
    request: HuaweiConnectRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Connect a simulated Huawei device; its data is labelled simulated."""
    return get_wearables_compat_service().huawei.connect_simulated(
        user_id,
        request.device_type,
    )


@huawei_router.get("/connection-status")
def get_huawei_connection_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Report the caller's Huawei connection, if any."""
    return get_wearables_compat_service().huawei.connection_status(user_id)


@huawei_router.post("/disconnect")
def disconnect_huawei(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Remove the caller's Huawei connection."""
    return get_wearables_compat_service().huawei.disconnect(user_id)


@huawei_router.get("/auth-url")
def get_huawei_auth_url(
    redirect_uri: str = Query(...),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Refuse Huawei sign-in with 501."""
    return get_wearables_compat_service().huawei.auth_url(user_id, redirect_uri)


@huawei_router.post("/auth/callback")
def huawei_oauth_callback(
    request: HuaweiOAuthCallbackRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Refuse a Huawei OAuth callback with 501; no token is invented."""
    return get_wearables_compat_service().huawei.complete_auth(
        user_id,
        request.code,
        request.redirect_uri,
        request.state,
    )


@huawei_router.get("/heart-rate")
def get_huawei_heart_rate(
    days_back: int = Query(7, ge=1, le=90),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated Huawei heart rate for a simulated connection."""
    try:
        return get_wearables_compat_service().huawei.heart_rate(user_id, days_back)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "Huawei not connected for user")
        ) from None


@huawei_router.get("/hrv")
def get_huawei_hrv(
    days_back: int = Query(7, ge=1, le=90),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated Huawei HRV for a simulated connection."""
    try:
        return get_wearables_compat_service().huawei.hrv(user_id, days_back)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "Huawei not connected for user")
        ) from None


@huawei_router.get("/stress")
def get_huawei_stress(
    days_back: int = Query(7, ge=1, le=90),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated Huawei stress for a simulated connection."""
    try:
        return get_wearables_compat_service().huawei.stress(user_id, days_back)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "Huawei not connected for user")
        ) from None


@huawei_router.get("/spo2")
def get_huawei_spo2(
    days_back: int = Query(7, ge=1, le=90),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated Huawei SpO2 for a simulated connection."""
    try:
        return get_wearables_compat_service().huawei.spo2(user_id, days_back)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "Huawei not connected for user")
        ) from None


@huawei_router.get("/sleep")
def get_huawei_sleep(
    days_back: int = Query(7, ge=1, le=90),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated Huawei sleep for a simulated connection."""
    try:
        return get_wearables_compat_service().huawei.sleep(user_id, days_back)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "Huawei not connected for user")
        ) from None


@huawei_router.get("/activity")
def get_huawei_activity(
    days_back: int = Query(7, ge=1, le=90),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated Huawei activity for a simulated connection."""
    try:
        return get_wearables_compat_service().huawei.activity(user_id, days_back)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "Huawei not connected for user")
        ) from None


@huawei_router.get("/workouts")
def get_huawei_workouts(
    days_back: int = Query(30, ge=1, le=90),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated Huawei workouts for a simulated connection."""
    try:
        return get_wearables_compat_service().huawei.workouts(user_id, days_back)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "Huawei not connected for user")
        ) from None


@huawei_router.get("/daily-summary")
def get_huawei_daily_summary(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Summarise today's simulated Huawei values."""
    try:
        return get_wearables_compat_service().huawei.daily_summary(user_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "Huawei not connected for user")
        ) from None
