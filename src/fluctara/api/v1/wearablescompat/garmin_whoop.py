# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Garmin and WHOOP Compatibility Routes
"""Garmin and WHOOP compatibility routes under ``/api/v2/wearables``.

OAuth sign-in and its callback are refused with 501. Simulated connections belong to the
bearer-token subject. A data route answers 400 for an unsupported provider or without a
connection.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from fluctara.api.v1.deps import get_current_user_id
from fluctara.devices.wearables_compat import get_wearables_compat_service
from fluctara.refusals import refusal_detail

wearable_router = APIRouter(prefix="/api/v2/wearables", tags=["Garmin & Whoop"])


class WearableConnectRequest(BaseModel):
    """Select a Garmin or WHOOP provider for a simulated connection."""

    provider: str


class OAuthCallbackRequest(BaseModel):
    """Provider OAuth callback fields; the exchange is not integrated."""

    provider: str
    code: str
    redirect_uri: str
    state: str


@wearable_router.get("/status")
def get_wearable_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Count the caller's simulated Garmin and WHOOP connections."""
    return get_wearables_compat_service().garmin_whoop.status(user_id)


@wearable_router.post("/connect-simulated")
def connect_simulated_wearable(
    request: WearableConnectRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Connect a simulated Garmin or WHOOP account; its data is labelled simulated."""
    try:
        return get_wearables_compat_service().garmin_whoop.connect_simulated(
            user_id,
            request.provider,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "Invalid wearable request")
        ) from None


@wearable_router.get("/auth-url")
def get_auth_url(
    provider: str = Query(...),
    redirect_uri: str = Query(...),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Refuse provider sign-in with 501; an unknown provider is 400."""
    try:
        return get_wearables_compat_service().garmin_whoop.auth_url(user_id, provider, redirect_uri)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "Invalid wearable request")
        ) from None


@wearable_router.post("/auth/callback")
def oauth_callback(
    request: OAuthCallbackRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Refuse a provider OAuth callback with 501; no token is invented."""
    try:
        return get_wearables_compat_service().garmin_whoop.complete_auth(
            user_id,
            request.provider,
            request.code,
            request.redirect_uri,
            request.state,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "Invalid wearable request")
        ) from None


@wearable_router.get("/connection-status")
def get_connection_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Report whether Garmin and WHOOP connections exist for the caller."""
    return get_wearables_compat_service().garmin_whoop.connection_status(user_id)


@wearable_router.get("/stress")
def get_stress_data(
    days_back: int = Query(7, ge=1, le=90),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated Garmin stress values for a simulated connection."""
    try:
        return get_wearables_compat_service().garmin_whoop.stress(user_id, days_back)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "Invalid wearable request")
        ) from None


@wearable_router.get("/recovery")
def get_recovery_data(
    days_back: int = Query(7, ge=1, le=90),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated recovery values for the caller's simulated connections."""
    return get_wearables_compat_service().garmin_whoop.recovery(user_id, days_back)


@wearable_router.get("/sleep")
def get_sleep_data(
    days_back: int = Query(7, ge=1, le=90),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated sleep values for the caller's simulated connections."""
    return get_wearables_compat_service().garmin_whoop.sleep(user_id, days_back)


@wearable_router.get("/activity")
def get_activity_data(
    days_back: int = Query(7, ge=1, le=90),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated Garmin activity values for a simulated connection."""
    return get_wearables_compat_service().garmin_whoop.activity(user_id, days_back)


@wearable_router.get("/strain")
def get_strain_data(
    days_back: int = Query(7, ge=1, le=90),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return simulated WHOOP strain values for a simulated connection."""
    try:
        return get_wearables_compat_service().garmin_whoop.strain(user_id, days_back)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "Invalid wearable request")
        ) from None


@wearable_router.get("/readiness")
def get_readiness_score(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Combine simulated recovery values into a readiness score labelled simulated."""
    return get_wearables_compat_service().garmin_whoop.readiness(user_id)
