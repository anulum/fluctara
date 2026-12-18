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

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import biometric_choice_given, require_biometric_choice
from fluctara.devices.wearables_compat import (
    WebhookConfigurationError,
    WebhookDeliveryInProgress,
    get_wearables_compat_service,
)

router = APIRouter()


def _require_biometric_choice(user_id: str) -> None:
    """Refuse heart-rate and RR readings without the explicit biometric choice.

    HealthKit samples and the watch sessions they feed are biometric (see
    :func:`require_biometric_choice`).
    """
    require_biometric_choice(user_id)


def _iso_date(value: str, field: str) -> date:
    """Parse a query date, refusing a malformed one with a fixed sentence.

    The parser's own message ("Invalid isoformat string: ...") is not returned; the
    refusal names the query field and the expected form instead.

    Parameters
    ----------
    value : str
        The query value.
    field : str
        The query parameter name the caller used.

    Returns
    -------
    datetime.date
        The parsed calendar day.

    Raises
    ------
    fastapi.HTTPException
        400 when ``value`` is not an ISO calendar date.
    """
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(
            status_code=400, detail=f"{field} must be an ISO date (YYYY-MM-DD)"
        ) from None


wearable_router = APIRouter(prefix="/api/v2/wearables", tags=["Garmin & Whoop"])
terra_router = APIRouter(prefix="/api/v2/terra", tags=["Terra Unified API"])
apple_watch_router = APIRouter(prefix="/api/v2/apple-watch", tags=["Apple Watch HRV"])
huawei_router = APIRouter(prefix="/api/v2/huawei", tags=["Huawei Health"])
emotibit_router = APIRouter(prefix="/api/v2/emotibit", tags=["EmotiBit Biometrics"])
dexcom_router = APIRouter(prefix="/api/v2/dexcom", tags=["Dexcom Share CGM"])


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


class WearableConnectRequest(BaseModel):
    """Select a Garmin or WHOOP provider for a simulated connection."""

    provider: str


class OAuthCallbackRequest(BaseModel):
    """Provider OAuth callback fields; the exchange is not integrated."""

    provider: str
    code: str
    redirect_uri: str
    state: str


class HuaweiConnectRequest(BaseModel):
    """Select the Huawei device type for a simulated connection."""

    device_type: str = "watch_gt4"


class HuaweiOAuthCallbackRequest(BaseModel):
    """Huawei OAuth callback fields; the exchange is not integrated."""

    code: str
    redirect_uri: str
    state: str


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


@apple_watch_router.get("/status")
def get_apple_watch_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return the Apple Watch bridge's registered-device and session counts."""
    return get_wearables_compat_service().apple_status()


@apple_watch_router.post("/register")
def register_device(
    request: DeviceRegistrationRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Register an Apple Watch reported by the caller's companion app."""
    return get_wearables_compat_service().apple_register_device(
        user_id,
        {
            "device_id": request.device_id,
            "name": request.name,
            "model": request.model,
            "os_version": request.os_version,
        },
    )


@apple_watch_router.post("/connect-simulated")
def connect_simulated_watch(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Connect a simulated Apple Watch, labelled as simulated."""
    return get_wearables_compat_service().apple_connect_simulated(user_id)


@apple_watch_router.get("/devices")
def get_devices(user_id: str = Depends(get_current_user_id)) -> list[dict[str, Any]]:
    """List the caller's registered Apple Watches."""
    return get_wearables_compat_service().apple_get_devices(user_id)


@apple_watch_router.post("/session/start")
def start_watch_session(
    request: WatchSessionRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Start a watch session; an unknown device is 404."""
    _require_biometric_choice(user_id)
    try:
        return get_wearables_compat_service().apple_start_session(
            user_id,
            request.device_id,
            request.workout_type,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@apple_watch_router.post("/session/{session_id}/stop")
def stop_watch_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Stop one of the caller's watch sessions; another's is 404."""
    try:
        return get_wearables_compat_service().apple_stop_session(user_id, session_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@apple_watch_router.get("/session/{session_id}/state")
def get_watch_session_state(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return live metrics computed from samples pushed into the session."""
    try:
        return get_wearables_compat_service().apple_get_session_state(user_id, session_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from None


@apple_watch_router.post("/healthkit/sync")
def sync_healthkit(
    request: HealthKitSyncRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Report the HealthKit sample counts retained for the caller."""
    return get_wearables_compat_service().apple_sync_healthkit(user_id, request.days_back)


@apple_watch_router.post("/healthkit/push")
def push_healthkit_data(
    request: PushDataRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Accept HealthKit samples from a companion app; non-numeric values are 400."""
    _require_biometric_choice(user_id)
    try:
        return get_wearables_compat_service().apple_push_data(
            user_id,
            request.data_type,
            request.samples,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@apple_watch_router.get("/daily-summary")
def get_daily_summary(
    user_id: str = Depends(get_current_user_id),
    query_date: str | None = Query(None, alias="date"),
) -> dict[str, Any]:
    """Summarise one day of pushed HealthKit samples."""
    try:
        parsed = _iso_date(query_date, "date") if query_date else date.today()
        return get_wearables_compat_service().apple_daily_summary(user_id, parsed)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@wearable_router.get("/status")
def get_wearable_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return Garmin and WHOOP simulated connection counts."""
    return get_wearables_compat_service().wearable_status()


@wearable_router.post("/connect-simulated")
def connect_simulated_wearable(
    request: WearableConnectRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Connect a simulated Garmin or WHOOP account; its data is labelled simulated."""
    try:
        return get_wearables_compat_service().wearable_connect_simulated(
            user_id,
            request.provider,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@wearable_router.get("/auth-url")
def get_auth_url(
    provider: str = Query(...),
    redirect_uri: str = Query(...),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Refuse provider sign-in with 501; an unknown provider is 400."""
    try:
        return get_wearables_compat_service().wearable_auth_url(user_id, provider, redirect_uri)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@wearable_router.post("/auth/callback")
def oauth_callback(
    request: OAuthCallbackRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Refuse a provider OAuth callback with 501; no token is invented."""
    try:
        return get_wearables_compat_service().wearable_complete_auth(
            user_id,
            request.provider,
            request.code,
            request.redirect_uri,
            request.state,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@wearable_router.get("/connection-status")
def get_connection_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Report whether Garmin and WHOOP connections exist for the caller."""
    return get_wearables_compat_service().wearable_connection_status(user_id)


@wearable_router.get("/stress")
def get_stress_data(
    days_back: int = Query(7, ge=1, le=90),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated Garmin stress values for a simulated connection."""
    try:
        return get_wearables_compat_service().wearable_stress(user_id, days_back)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@wearable_router.get("/recovery")
def get_recovery_data(
    days_back: int = Query(7, ge=1, le=90),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated recovery values for the caller's simulated connections."""
    return get_wearables_compat_service().wearable_recovery(user_id, days_back)


@wearable_router.get("/sleep")
def get_sleep_data(
    days_back: int = Query(7, ge=1, le=90),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated sleep values for the caller's simulated connections."""
    return get_wearables_compat_service().wearable_sleep(user_id, days_back)


@wearable_router.get("/activity")
def get_activity_data(
    days_back: int = Query(7, ge=1, le=90),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated Garmin activity values for a simulated connection."""
    return get_wearables_compat_service().wearable_activity(user_id, days_back)


@wearable_router.get("/strain")
def get_strain_data(
    days_back: int = Query(7, ge=1, le=90),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated WHOOP strain values for a simulated connection."""
    try:
        return get_wearables_compat_service().wearable_strain(user_id, days_back)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@wearable_router.get("/readiness")
def get_readiness_score(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Combine simulated recovery values into a readiness score labelled simulated."""
    return get_wearables_compat_service().wearable_readiness(user_id)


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


@huawei_router.get("/status")
def get_huawei_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return the Huawei bridge's supported devices and features."""
    return get_wearables_compat_service().huawei_status()


@huawei_router.post("/connect-simulated")
def connect_simulated_huawei(
    request: HuaweiConnectRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Connect a simulated Huawei device; its data is labelled simulated."""
    return get_wearables_compat_service().huawei_connect_simulated(
        user_id,
        request.device_type,
    )


@huawei_router.get("/connection-status")
def get_huawei_connection_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Report the caller's Huawei connection, if any."""
    return get_wearables_compat_service().huawei_connection_status(user_id)


@huawei_router.post("/disconnect")
def disconnect_huawei(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Remove the caller's Huawei connection."""
    return get_wearables_compat_service().huawei_disconnect(user_id)


@huawei_router.get("/auth-url")
def get_huawei_auth_url(
    redirect_uri: str = Query(...),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Refuse Huawei sign-in with 501."""
    return get_wearables_compat_service().huawei_auth_url(user_id, redirect_uri)


@huawei_router.post("/auth/callback")
def huawei_oauth_callback(
    request: HuaweiOAuthCallbackRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Refuse a Huawei OAuth callback with 501; no token is invented."""
    return get_wearables_compat_service().huawei_complete_auth(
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
        return get_wearables_compat_service().huawei_heart_rate(user_id, days_back)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@huawei_router.get("/hrv")
def get_huawei_hrv(
    days_back: int = Query(7, ge=1, le=90),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated Huawei HRV for a simulated connection."""
    try:
        return get_wearables_compat_service().huawei_hrv(user_id, days_back)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@huawei_router.get("/stress")
def get_huawei_stress(
    days_back: int = Query(7, ge=1, le=90),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated Huawei stress for a simulated connection."""
    try:
        return get_wearables_compat_service().huawei_stress(user_id, days_back)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@huawei_router.get("/spo2")
def get_huawei_spo2(
    days_back: int = Query(7, ge=1, le=90),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated Huawei SpO2 for a simulated connection."""
    try:
        return get_wearables_compat_service().huawei_spo2(user_id, days_back)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@huawei_router.get("/sleep")
def get_huawei_sleep(
    days_back: int = Query(7, ge=1, le=90),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated Huawei sleep for a simulated connection."""
    try:
        return get_wearables_compat_service().huawei_sleep(user_id, days_back)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@huawei_router.get("/activity")
def get_huawei_activity(
    days_back: int = Query(7, ge=1, le=90),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated Huawei activity for a simulated connection."""
    try:
        return get_wearables_compat_service().huawei_activity(user_id, days_back)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@huawei_router.get("/workouts")
def get_huawei_workouts(
    days_back: int = Query(30, ge=1, le=90),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated Huawei workouts for a simulated connection."""
    try:
        return get_wearables_compat_service().huawei_workouts(user_id, days_back)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@huawei_router.get("/daily-summary")
def get_huawei_daily_summary(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Summarise today's simulated Huawei values."""
    try:
        return get_wearables_compat_service().huawei_daily_summary(user_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@emotibit_router.get("/status")
def get_emotibit_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Report the caller's EmotiBit connection and buffer sizes."""
    return get_wearables_compat_service().emotibit_status(user_id)


@emotibit_router.post("/connect/simulated")
def connect_emotibit_simulated(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Connect a simulated EmotiBit for the caller."""
    return get_wearables_compat_service().emotibit_connect_simulated(user_id)


@emotibit_router.get("/discover")
async def discover_emotibit_devices() -> dict[str, Any]:
    """List the simulated EmotiBit the bridge can connect."""
    return await get_wearables_compat_service().emotibit_discover()


@emotibit_router.post("/disconnect")
def disconnect_emotibit(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Disconnect the caller's EmotiBit."""
    return get_wearables_compat_service().emotibit_disconnect(user_id)


@emotibit_router.post("/stream/start")
def start_emotibit_streaming(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Start generating simulated EmotiBit snapshots."""
    try:
        return get_wearables_compat_service().emotibit_start_streaming(user_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@emotibit_router.post("/stream/stop")
def stop_emotibit_streaming(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Stop generating simulated EmotiBit snapshots."""
    try:
        return get_wearables_compat_service().emotibit_stop_streaming(user_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@emotibit_router.get("/snapshot")
def get_emotibit_snapshot(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return the latest simulated EmotiBit snapshot."""
    try:
        return get_wearables_compat_service().emotibit_snapshot(user_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@emotibit_router.get("/snapshots")
def get_emotibit_snapshots(
    minutes: int = Query(60, ge=1, le=1440),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated EmotiBit snapshots from the last minutes."""
    try:
        return get_wearables_compat_service().emotibit_snapshots(user_id, minutes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@emotibit_router.get("/ppg")
def get_emotibit_ppg(
    seconds: int = Query(60, ge=1, le=300),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated EmotiBit PPG values from the last seconds."""
    try:
        return get_wearables_compat_service().emotibit_ppg(user_id, seconds)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@emotibit_router.get("/eda")
def get_emotibit_eda(
    minutes: int = Query(60, ge=1, le=1440),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated EmotiBit EDA values from the last minutes."""
    try:
        return get_wearables_compat_service().emotibit_eda(user_id, minutes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@emotibit_router.get("/heart-rate")
def get_emotibit_heart_rate(
    minutes: int = Query(60, ge=1, le=1440),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated EmotiBit heart rate from the last minutes."""
    try:
        return get_wearables_compat_service().emotibit_heart_rate(user_id, minutes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@emotibit_router.get("/stress")
def get_emotibit_stress(
    minutes: int = Query(60, ge=1, le=1440),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated EmotiBit stress from the last minutes."""
    try:
        return get_wearables_compat_service().emotibit_stress(user_id, minutes)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None


@dexcom_router.get("/status")
def get_dexcom_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Report that no Dexcom connection exists and what one would need."""
    return get_wearables_compat_service().dexcom_status(user_id)


@dexcom_router.post("/connect")
def connect_dexcom(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Refuse a Dexcom connection with 501; no credentials are read or retained."""
    return get_wearables_compat_service().dexcom_connect(user_id)


@dexcom_router.post("/disconnect")
def disconnect_dexcom(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Acknowledge a Dexcom disconnect; no connection is ever held."""
    return get_wearables_compat_service().dexcom_disconnect(user_id)


@dexcom_router.get("/current")
def get_dexcom_current(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Refuse a current Dexcom reading with 501; no Dexcom data is read."""
    return get_wearables_compat_service().dexcom_current(user_id)


@dexcom_router.get("/readings")
def get_dexcom_readings(
    hours: int = Query(24, ge=1, le=24),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Refuse Dexcom history with 501; no Dexcom data is read."""
    return get_wearables_compat_service().dexcom_readings(user_id, hours)


@dexcom_router.post("/polling/start")
def start_dexcom_polling(
    interval: int = Query(300, ge=60, le=900),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Refuse Dexcom polling with 501; no Dexcom data is read."""
    return get_wearables_compat_service().dexcom_start_polling(user_id, interval)


@dexcom_router.post("/polling/stop")
def stop_dexcom_polling(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Refuse Dexcom polling control with 501; no Dexcom data is read."""
    return get_wearables_compat_service().dexcom_stop_polling(user_id)


router.include_router(wearable_router)
router.include_router(terra_router)
router.include_router(apple_watch_router)
router.include_router(huawei_router)
router.include_router(emotibit_router)
router.include_router(dexcom_router)
