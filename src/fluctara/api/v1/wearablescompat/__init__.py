# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wearables Compatibility
"""Standalone-compatible wearable bridge routes.

Authorisation (lead first): the owner of every wearable connection, watch
session, CGM link, EmotiBit device and Terra connection is taken only from the
bearer token. A device / session / connection is confined to the caller who
created it — a foreign or unknown id is refused as if it were missing so ids
cannot be probed across accounts.

The Terra ``user_id`` on the ``/api/v2/terra/data/*`` and
``/api/v2/terra/users/{terra_user_id}`` routes is the Terra-platform user
identifier returned by a connect call — a cross-reference into the provider's
namespace, not the caller's Fluctara identity — so it stays a path/query
parameter, but the route now confirms the caller owns that Terra connection (its
``reference_id`` matches the bearer-token subject) before returning any data or
disconnecting it. ``/api/v2/terra/users`` lists only the caller's own
connections. The Terra webhook is a signature-verified machine-to-machine
callback from Terra, so it carries no bearer subject; the ``reference_id`` it
records is the connection's owner for these checks.

Heart rates and RR intervals are biometric: pushing HealthKit samples and starting a
watch session need the explicit ``PUR-BIOMETRIC`` choice and otherwise answer 403
``privacy_choice_required``. A Terra webhook is retained only when the owning account
has made that choice. Withdrawing it drops the account's pushed samples, watch sessions
and retained Terra events
(:func:`fluctara.devices.wearables_compat.forget_wearable_readings`).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import biometric_choice_given
from fluctara.devices.wearables_compat import (
    WebhookConfigurationError,
    WebhookDeliveryInProgress,
    get_wearables_compat_service,
)

from .apple_watch import apple_watch_router
from .common import _iso_date
from .dexcom import dexcom_router
from .emotibit import emotibit_router
from .garmin_whoop import wearable_router
from .huawei import huawei_router

router = APIRouter()


terra_router = APIRouter(prefix="/api/v2/terra", tags=["Terra Unified API"])


class TerraConnectRequest(BaseModel):
    """Terra widget options; the widget is not integrated."""

    providers: list[str] | None = None
    success_url: str | None = None
    failure_url: str | None = None


class TerraSimulatedConnectRequest(BaseModel):
    """Select the provider of a simulated Terra user."""

    provider: str = "GARMIN"


class TerraWebhookRequest(BaseModel):
    """Raw Terra webhook body and its HMAC signature."""

    payload: str
    signature: str


@terra_router.get("/status")
def get_terra_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return the Terra bridge status, which offers simulated users only."""
    return get_wearables_compat_service().terra_status()


@terra_router.get("/providers")
def get_terra_providers() -> dict[str, Any]:
    """List the provider names Terra would accept."""
    return get_wearables_compat_service().terra_providers()


@terra_router.post("/connect/widget")
def generate_terra_widget(
    request: TerraConnectRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Refuse a Terra widget link with 501; unknown providers are 400."""
    try:
        return get_wearables_compat_service().terra_generate_widget(
            user_id,
            request.providers,
            request.success_url,
            request.failure_url,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@terra_router.post("/connect/simulated")
def connect_terra_simulated(
    request: TerraSimulatedConnectRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Create a simulated Terra user owned by the caller."""
    try:
        return get_wearables_compat_service().terra_connect_simulated(
            user_id,
            request.provider,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@terra_router.get("/users")
def get_terra_connected_users(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """List the Terra users the caller owns."""
    return get_wearables_compat_service().terra_users(user_id)


@terra_router.delete("/users/{terra_user_id}")
def disconnect_terra_user(
    terra_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Remove one of the caller's Terra users; another's is 404."""
    try:
        return get_wearables_compat_service().terra_disconnect_user(user_id, terra_user_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@terra_router.get("/data/sleep")
def get_terra_sleep_data(
    terra_user_id: str = Query(..., alias="user_id", description="Terra user ID"),
    start_date: str = Query(..., description="Start date (YYYY-MM-DD)"),
    end_date: str | None = Query(None, description="End date (YYYY-MM-DD)"),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated sleep data for a simulated Terra user; a real user is 501."""
    try:
        return get_wearables_compat_service().terra_sleep(
            user_id,
            terra_user_id,
            _iso_date(start_date, "start_date"),
            _iso_date(end_date, "end_date") if end_date else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@terra_router.get("/data/daily")
def get_terra_daily_data(
    terra_user_id: str = Query(..., alias="user_id", description="Terra user ID"),
    start_date: str = Query(..., description="Start date (YYYY-MM-DD)"),
    end_date: str | None = Query(None, description="End date (YYYY-MM-DD)"),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated daily data for a simulated Terra user; a real user is 501."""
    try:
        return get_wearables_compat_service().terra_daily(
            user_id,
            terra_user_id,
            _iso_date(start_date, "start_date"),
            _iso_date(end_date, "end_date") if end_date else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@terra_router.get("/data/activity")
def get_terra_activity_data(
    terra_user_id: str = Query(..., alias="user_id", description="Terra user ID"),
    start_date: str = Query(..., description="Start date (YYYY-MM-DD)"),
    end_date: str | None = Query(None, description="End date (YYYY-MM-DD)"),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated activity data for a simulated Terra user; a real user is 501."""
    try:
        return get_wearables_compat_service().terra_activity(
            user_id,
            terra_user_id,
            _iso_date(start_date, "start_date"),
            _iso_date(end_date, "end_date") if end_date else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@terra_router.get("/data/body")
def get_terra_body_data(
    terra_user_id: str = Query(..., alias="user_id", description="Terra user ID"),
    start_date: str = Query(..., description="Start date (YYYY-MM-DD)"),
    end_date: str | None = Query(None, description="End date (YYYY-MM-DD)"),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated body data for a simulated Terra user; a real user is 501."""
    try:
        return get_wearables_compat_service().terra_body(
            user_id,
            terra_user_id,
            _iso_date(start_date, "start_date"),
            _iso_date(end_date, "end_date") if end_date else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@terra_router.get("/data/nutrition")
def get_terra_nutrition_data(
    terra_user_id: str = Query(..., alias="user_id", description="Terra user ID"),
    start_date: str = Query(..., description="Start date (YYYY-MM-DD)"),
    end_date: str | None = Query(None, description="End date (YYYY-MM-DD)"),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated nutrition data for a simulated Terra user; a real user is 501."""
    try:
        return get_wearables_compat_service().terra_nutrition(
            user_id,
            terra_user_id,
            _iso_date(start_date, "start_date"),
            _iso_date(end_date, "end_date") if end_date else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@terra_router.get("/data/comprehensive")
def get_terra_comprehensive_data(
    terra_user_id: str = Query(..., alias="user_id", description="Terra user ID"),
    start_date: str = Query(..., description="Start date (YYYY-MM-DD)"),
    end_date: str | None = Query(None, description="End date (YYYY-MM-DD)"),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return every simulated Terra data type for a simulated user over a date range."""
    try:
        return get_wearables_compat_service().terra_comprehensive(
            user_id,
            terra_user_id,
            _iso_date(start_date, "start_date"),
            _iso_date(end_date, "end_date") if end_date else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@terra_router.post("/webhook")
def handle_terra_webhook(request: TerraWebhookRequest) -> dict[str, Any]:
    """Verify a Terra webhook and retain it with its owner's biometric choice; no secret is 503.

    A verified delivery that was already processed returns HTTP 200 with
    ``already processed``. An invalid signature stays HTTP 400.
    """
    try:
        return get_wearables_compat_service().terra_process_webhook(
            request.payload,
            request.signature,
            may_retain=biometric_choice_given,
        )
    except WebhookConfigurationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except WebhookDeliveryInProgress:
        raise HTTPException(
            status_code=503,
            detail="webhook is already being processed",
            headers={"Retry-After": "2"},
        ) from None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


router.include_router(wearable_router)
router.include_router(terra_router)
router.include_router(apple_watch_router)
router.include_router(huawei_router)
router.include_router(emotibit_router)
router.include_router(dexcom_router)
