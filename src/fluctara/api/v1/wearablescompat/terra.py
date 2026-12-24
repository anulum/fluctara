# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Terra Compatibility Routes
"""Terra compatibility routes under ``/api/v2/terra``.

The Terra ``user_id`` on the ``/data/*`` and ``/users/{terra_user_id}`` routes is the
Terra-platform user identifier returned by a connect call. It is a cross-reference into the
provider's namespace, not the caller's Fluctara identity, so it stays a path or query
parameter. Each route first confirms that the caller owns that Terra connection: its
``reference_id`` must match the bearer-token subject. ``/users`` lists only the caller's own
connections. The webhook is a signature-verified machine-to-machine callback from Terra, so
it carries no bearer subject. It is retained only when the connection's owner has made the
biometric choice.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import biometric_choice_given
from fluctara.api.v1.wearablescompat.common import _iso_date
from fluctara.devices.wearables_compat import get_wearables_compat_service
from fluctara.devices.wearables_compat_bridges.terra import (
    WebhookConfigurationError,
    WebhookDeliveryInProgress,
)
from fluctara.refusals import refusal_detail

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
    """Report the bridge and the number of Terra connections owned by the caller."""
    return get_wearables_compat_service().terra.status(user_id)


@terra_router.get("/providers")
def get_terra_providers() -> dict[str, Any]:
    """List the provider names Terra would accept."""
    return get_wearables_compat_service().terra.providers()


@terra_router.post("/connect/widget")
def generate_terra_widget(
    request: TerraConnectRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Refuse a Terra widget link with 501; unknown providers are 400."""
    try:
        return get_wearables_compat_service().terra.generate_widget(
            user_id,
            request.providers,
            request.success_url,
            request.failure_url,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "Invalid Terra request")
        ) from None


@terra_router.post("/connect/simulated")
def connect_terra_simulated(
    request: TerraSimulatedConnectRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Create a simulated Terra user owned by the caller."""
    try:
        return get_wearables_compat_service().terra.connect_simulated(
            user_id,
            request.provider,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "Invalid Terra request")
        ) from None


@terra_router.get("/users")
def get_terra_connected_users(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """List the Terra users the caller owns."""
    return get_wearables_compat_service().terra.users(user_id)


@terra_router.delete("/users/{terra_user_id}")
def disconnect_terra_user(
    terra_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Remove one of the caller's Terra users; another's is 404."""
    try:
        return get_wearables_compat_service().terra.disconnect_user(user_id, terra_user_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=404, detail=refusal_detail(exc, "Invalid Terra request")
        ) from None


@terra_router.get("/data/sleep")
def get_terra_sleep_data(
    terra_user_id: str = Query(..., alias="user_id", description="Terra user ID"),
    start_date: str = Query(..., description="Start date (YYYY-MM-DD)"),
    end_date: str | None = Query(None, description="End date (YYYY-MM-DD)"),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated sleep data for a simulated Terra user; a real user is 501."""
    try:
        return get_wearables_compat_service().terra.sleep(
            user_id,
            terra_user_id,
            _iso_date(start_date, "start_date"),
            _iso_date(end_date, "end_date") if end_date else None,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "Invalid Terra request")
        ) from None


@terra_router.get("/data/daily")
def get_terra_daily_data(
    terra_user_id: str = Query(..., alias="user_id", description="Terra user ID"),
    start_date: str = Query(..., description="Start date (YYYY-MM-DD)"),
    end_date: str | None = Query(None, description="End date (YYYY-MM-DD)"),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated daily data for a simulated Terra user; a real user is 501."""
    try:
        return get_wearables_compat_service().terra.daily(
            user_id,
            terra_user_id,
            _iso_date(start_date, "start_date"),
            _iso_date(end_date, "end_date") if end_date else None,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "Invalid Terra request")
        ) from None


@terra_router.get("/data/activity")
def get_terra_activity_data(
    terra_user_id: str = Query(..., alias="user_id", description="Terra user ID"),
    start_date: str = Query(..., description="Start date (YYYY-MM-DD)"),
    end_date: str | None = Query(None, description="End date (YYYY-MM-DD)"),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated activity data for a simulated Terra user; a real user is 501."""
    try:
        return get_wearables_compat_service().terra.activity(
            user_id,
            terra_user_id,
            _iso_date(start_date, "start_date"),
            _iso_date(end_date, "end_date") if end_date else None,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "Invalid Terra request")
        ) from None


@terra_router.get("/data/body")
def get_terra_body_data(
    terra_user_id: str = Query(..., alias="user_id", description="Terra user ID"),
    start_date: str = Query(..., description="Start date (YYYY-MM-DD)"),
    end_date: str | None = Query(None, description="End date (YYYY-MM-DD)"),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated body data for a simulated Terra user; a real user is 501."""
    try:
        return get_wearables_compat_service().terra.body_data(
            user_id,
            terra_user_id,
            _iso_date(start_date, "start_date"),
            _iso_date(end_date, "end_date") if end_date else None,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "Invalid Terra request")
        ) from None


@terra_router.get("/data/nutrition")
def get_terra_nutrition_data(
    terra_user_id: str = Query(..., alias="user_id", description="Terra user ID"),
    start_date: str = Query(..., description="Start date (YYYY-MM-DD)"),
    end_date: str | None = Query(None, description="End date (YYYY-MM-DD)"),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated nutrition data for a simulated Terra user; a real user is 501."""
    try:
        return get_wearables_compat_service().terra.nutrition(
            user_id,
            terra_user_id,
            _iso_date(start_date, "start_date"),
            _iso_date(end_date, "end_date") if end_date else None,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "Invalid Terra request")
        ) from None


@terra_router.get("/data/comprehensive")
def get_terra_comprehensive_data(
    terra_user_id: str = Query(..., alias="user_id", description="Terra user ID"),
    start_date: str = Query(..., description="Start date (YYYY-MM-DD)"),
    end_date: str | None = Query(None, description="End date (YYYY-MM-DD)"),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return every simulated Terra data type for a simulated user over a date range."""
    try:
        return get_wearables_compat_service().terra.comprehensive(
            user_id,
            terra_user_id,
            _iso_date(start_date, "start_date"),
            _iso_date(end_date, "end_date") if end_date else None,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "Invalid Terra request")
        ) from None


@terra_router.post("/webhook")
def handle_terra_webhook(request: TerraWebhookRequest) -> dict[str, Any]:
    """Verify a Terra webhook and retain it with its owner's biometric choice; no secret is 503.

    A verified delivery that was already processed returns HTTP 200 with
    ``already processed``. An invalid signature stays HTTP 400.
    """
    try:
        return get_wearables_compat_service().terra.process_webhook(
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
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "Invalid Terra webhook payload")
        ) from None
