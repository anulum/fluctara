# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Google Health account and notification routes
"""Bind Google Health to an authenticated account and accept signed change notices.

The registered browser redirect must forward the state and code as authenticated
JSON. Neither is accepted as a query parameter. The webhook instead authenticates
the full Authorization header and Google's signature over the original bytes.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Coroutine, Iterator
from functools import lru_cache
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
from fluctara.health_data.connectors.google_connection import GoogleConnection
from fluctara.health_data.connectors.google_inbox import GoogleInbox
from fluctara.health_data.connectors.google_notifications import GoogleHealthWebhook
from fluctara.health_data.connectors.google_oauth import GoogleOAuthError
from fluctara.health_data.observations import ObservationRefused
from fluctara.health_data.store import ObservationLimitReached


class _GoogleRoute(APIRoute):
    """Keep OAuth fields out of validation errors and transient responses out of caches."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handler = super().get_route_handler()

        async def protected(request: Request) -> Response:
            try:
                response = await handler(request)
            except ConnectorRefused, ObservationRefused:
                raise HTTPException(400, "Google Health request refused") from None
            except GoogleOAuthError, httpx.HTTPError:
                raise HTTPException(502, "Google Health authorization failed") from None
            except ObservationLimitReached:
                raise HTTPException(409, "Observation limit reached") from None
            response.headers["Cache-Control"] = "no-store"
            return response

        return protected


router = APIRouter(
    prefix="/api/v1/health-data/google-health", tags=["health-data"], route_class=_GoogleRoute
)

UserId = Annotated[str, Depends(get_current_user_id)]
Database = Annotated[Session, Depends(get_db)]


class GoogleAuthorization(BaseModel):
    """Select an existing consent belonging to the authenticated account."""

    model_config = ConfigDict(extra="forbid")
    consent_id: str = Field(min_length=1, max_length=64)


class GoogleCallback(BaseModel):
    """Return the single-use OAuth state and browser authorization code."""

    model_config = ConfigDict(extra="forbid")
    state: str = Field(min_length=1, max_length=128, repr=False)
    code: str = Field(min_length=1, max_length=8192, repr=False)


def _setting(key: str) -> str:
    name = "FLUCTARA_GOOGLE_HEALTH_" + key
    value = os.getenv(name, "")
    if not value.strip():
        raise HTTPException(501, f"Google Health requires operator configuration of {name}")
    return value


def google_connection(db: Database) -> Iterator[GoogleConnection]:
    """Use operator credentials and one dedicated client per account request."""
    client_id = _setting("CLIENT_ID")
    secret = _setting("CLIENT_SECRET")
    redirect = _setting("REDIRECT_URI")
    if not phi_seal_enabled():
        raise HTTPException(501, "Google Health requires encrypted storage")
    with httpx.Client(base_url="https://health.googleapis.com", trust_env=False) as client:
        yield GoogleConnection(db, client, client_id, secret, redirect)


Connection = Annotated[GoogleConnection, Depends(google_connection)]


@router.post("/authorize", dependencies=[Depends(require_device_slot)])
def authorize_google_health(
    body: GoogleAuthorization, user_id: UserId, connection: Connection
) -> dict[str, str]:
    """Begin a consent-bound browser authorization with one-use state."""
    return {"authorization_url": connection.begin(user_id, body.consent_id)}


@router.post("/callback")
def complete_google_health(
    body: GoogleCallback, user_id: UserId, connection: Connection
) -> dict[str, str | bool]:
    """Exchange a browser code for sealed credentials and return connection status."""
    return connection.complete(user_id, body.state, body.code)


@router.post("/sync")
def sync_google_health(user_id: UserId, connection: Connection) -> SyncReceipt:
    """Run one bounded import and report progress without credentials or cursor."""
    return connection.sync(user_id)


@router.get("/connection")
def google_health_status(user_id: UserId, connection: Connection) -> dict[str, str | bool] | None:
    """Return the caller's local binding without any provider identifiers or credentials."""
    return connection.status(user_id, "google_health")


@router.delete("/connection")
def disconnect_google_health(user_id: UserId, connection: Connection) -> dict[str, bool]:
    """Disconnect the caller's Google account without erasing past observations."""
    return {"disconnected": connection.disconnect(user_id)}


@lru_cache(maxsize=1)
def _receiver(secret: str) -> GoogleHealthWebhook:
    """Reuse the signing key cache until the operator changes the secret."""
    return GoogleHealthWebhook(secret)


def google_receiver() -> GoogleHealthWebhook:
    """Share the key cache across deliveries for the current subscriber."""
    return _receiver(_setting("WEBHOOK_SECRET"))


async def _raw_body(request: Request) -> bytes:
    """Bound chunked deliveries even when no Content-Length was supplied."""
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 1_048_576:
            raise HTTPException(413, "Google Health notification too large")
        body.extend(chunk)
    return bytes(body)


@router.post("/webhook", response_class=Response, responses={204: {"description": "Accepted"}})
def google_health_webhook(
    request: Request,
    body: Annotated[bytes, Depends(_raw_body)],
    db: Database,
    receiver: Annotated[GoogleHealthWebhook, Depends(google_receiver)],
) -> Response:
    """Accept authorized verification and queue verified subscription changes."""
    subscriptions = {name.strip() for name in _setting("SUBSCRIPTION").split(",")}
    try:
        events = receiver.receive(
            body,
            request.headers.get("authorization"),
            request.headers.get("google-health-api-signature"),
        )
    except PermissionError:
        raise HTTPException(401, "Invalid Google Health authentication") from None
    except ValueError:
        raise HTTPException(400, "Invalid Google Health notification") from None
    except RuntimeError:
        raise HTTPException(503, "Google Health signing keys unavailable") from None
    if not events:
        return Response(status_code=200)
    GoogleInbox(db).deliver(
        tuple(event for event in events if event.subscription_name in subscriptions)
    )
    return Response(status_code=204)
