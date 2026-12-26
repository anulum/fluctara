# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Oura account and notification routes
"""Bind Oura to an authenticated account and accept signed change notices.

The authenticated account posts the browser code and state. Only the exact
challenge and notification routes use provider authentication.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Coroutine, Iterator
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.device_allowance import require_device_slot
from fluctara.db.deps import Session, get_db
from fluctara.db.field_seal import phi_seal_enabled
from fluctara.health_data.connectors.core import ConnectorRefused, SyncReceipt
from fluctara.health_data.connectors.oura_connection import OuraConnection, OuraInbox
from fluctara.health_data.connectors.oura_notifications import OuraWebhook, OuraWebhookError
from fluctara.health_data.connectors.oura_oauth import OuraOAuthError
from fluctara.health_data.observations import ObservationRefused
from fluctara.health_data.store import ObservationLimitReached


class _OuraRoute(APIRoute):
    """Keep OAuth fields out of validation errors and transient responses out of caches."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def protected(request: Request) -> Response:
            try:
                response = await handler(request)
            except OuraOAuthError, httpx.HTTPError:
                raise HTTPException(502, "Oura authorization failed") from None
            except ConnectorRefused, ObservationRefused:
                raise HTTPException(400, "Oura request refused") from None
            except ObservationLimitReached:
                raise HTTPException(409, "Observation limit reached") from None
            response.headers["Cache-Control"] = "no-store"
            return response

        return protected


router = APIRouter(prefix="/api/v1/health-data/oura", tags=["health-data"], route_class=_OuraRoute)

UserId = Annotated[str, Depends(get_current_user_id)]
Database = Annotated[Session, Depends(get_db)]


class OuraAuthorization(BaseModel):
    """Select an existing consent belonging to the authenticated account."""

    model_config = ConfigDict(extra="forbid")
    consent_id: str = Field(min_length=1, max_length=64)


class OuraCallback(BaseModel):
    """Return the single-use OAuth state and browser authorization code."""

    model_config = ConfigDict(extra="forbid")
    state: str = Field(min_length=1, max_length=128, repr=False)
    code: str = Field(min_length=1, max_length=8192, repr=False)


def _setting(key: str) -> str:
    name = "FLUCTARA_OURA_" + key
    value = os.getenv(name, "")
    if not value.strip():
        raise HTTPException(501, f"Oura requires operator configuration of {name}")
    return value


def oura_connection(db: Database) -> Iterator[OuraConnection]:
    """Use operator credentials and one dedicated client per account request."""
    client_id = _setting("CLIENT_ID")
    secret = _setting("CLIENT_SECRET")
    redirect = _setting("REDIRECT_URI")
    if not phi_seal_enabled():
        raise HTTPException(501, "Oura requires encrypted storage")
    with httpx.Client(base_url="https://api.ouraring.com", trust_env=False) as client:
        yield OuraConnection(db, client, client_id, secret, redirect)


Connection = Annotated[OuraConnection, Depends(oura_connection)]


@router.post("/authorize", dependencies=[Depends(require_device_slot)])
def authorize_oura(
    body: OuraAuthorization, user_id: UserId, connection: Connection
) -> dict[str, str]:
    """Begin a consent-bound browser authorization with one-use state."""
    return {"authorization_url": connection.begin(user_id, body.consent_id)}


@router.post("/callback")
def complete_oura(
    body: OuraCallback, user_id: UserId, connection: Connection
) -> dict[str, str | bool]:
    """Exchange a browser code for sealed credentials and return connection status."""
    return connection.complete(user_id, body.state, body.code)


@router.post("/sync")
def sync_oura(user_id: UserId, connection: Connection) -> SyncReceipt:
    """Run one bounded import and report progress without credentials or cursor."""
    return connection.sync(user_id)


@router.get("/connection")
def oura_status(user_id: UserId, connection: Connection) -> dict[str, str | bool] | None:
    """Return the caller's local binding without any provider identifiers or credentials."""
    return connection.status(user_id, "oura")


@router.delete("/connection")
def disconnect_oura(user_id: UserId, connection: Connection) -> dict[str, bool]:
    """Disconnect the caller's Oura account without erasing past observations."""
    return {"disconnected": connection.disconnect(user_id)}


def oura_receiver() -> OuraWebhook:
    """Use distinct operator credentials for signing and endpoint verification."""
    return OuraWebhook(_setting("CLIENT_SECRET"), _setting("VERIFICATION_TOKEN"))


Receiver = Annotated[OuraWebhook, Depends(oura_receiver)]


@router.get("/webhook")
def verify_oura_webhook(request: Request, receiver: Receiver) -> dict[str, str]:
    """Answer the provider challenge only with the configured verification token."""
    try:
        challenge = receiver.challenge(
            request.query_params.get("verification_token"), request.query_params.get("challenge")
        )
    except OuraWebhookError:
        raise HTTPException(401, "Invalid Oura verification") from None
    return {"challenge": challenge}


async def _raw_body(request: Request) -> bytes:
    """Keep the exact signed bytes and bound streamed requests."""
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 16384:
            raise HTTPException(413, "Oura notification too large")
        body.extend(chunk)
    return bytes(body)


@router.post("/webhook")
def oura_webhook(
    request: Request, body: Annotated[bytes, Depends(_raw_body)], db: Database, receiver: Receiver
) -> Response:
    """Queue a verified change without exposing whether this account is linked."""
    if not phi_seal_enabled():
        raise HTTPException(501, "Oura requires encrypted storage")
    try:
        event = receiver.verify(
            request.headers.get("x-oura-timestamp"), request.headers.get("x-oura-signature"), body
        )
    except OuraWebhookError:
        raise HTTPException(401, "Invalid Oura notification") from None
    OuraInbox(db).deliver(event)
    return Response(status_code=200)
