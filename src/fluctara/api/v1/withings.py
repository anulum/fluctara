# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Withings account and notification routes
"""Bind Withings to an authenticated account and accept authenticated change notices.

The authenticated account posts the browser code and state. Only the exact
webhook routes accept requests without a browser session.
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
from fluctara.health_data.connectors.withings_connection import WithingsConnection, WithingsInbox
from fluctara.health_data.connectors.withings_notifications import WithingsWebhookError
from fluctara.health_data.connectors.withings_oauth import WithingsOAuthError
from fluctara.health_data.observations import ObservationRefused
from fluctara.health_data.store import ObservationLimitReached


class _WithingsRoute(APIRoute):
    """Keep OAuth fields out of validation errors and transient responses out of caches."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        """Map connector errors to sanitized responses on the account routes."""
        handler = super().get_route_handler()

        async def protected(request: Request) -> Response:
            """Keep transient browser and connection responses out of caches."""
            try:
                response = await handler(request)
            except WithingsOAuthError, WithingsWebhookError, httpx.HTTPError:
                raise HTTPException(502, "Withings account operation failed") from None
            except ConnectorRefused, ObservationRefused:
                raise HTTPException(400, "Withings request refused") from None
            except ObservationLimitReached:
                raise HTTPException(409, "Observation limit reached") from None
            response.headers["Cache-Control"] = "no-store"
            return response

        return protected


router = APIRouter(
    prefix="/api/v1/health-data/withings", tags=["health-data"], route_class=_WithingsRoute
)

UserId = Annotated[str, Depends(get_current_user_id)]
Database = Annotated[Session, Depends(get_db)]


class WithingsAuthorization(BaseModel):
    """Select an existing consent belonging to the authenticated account."""

    model_config = ConfigDict(extra="forbid")
    consent_id: str = Field(min_length=1, max_length=64)


class WithingsCallback(BaseModel):
    """Return the single-use OAuth state and browser authorization code."""

    model_config = ConfigDict(extra="forbid")
    state: str = Field(min_length=43, max_length=43, repr=False)
    code: str = Field(min_length=1, max_length=8192, repr=False)


def _setting(key: str) -> str:
    """Require operator configuration without echoing its value."""
    name = "FLUCTARA_WITHINGS_" + key
    value = os.getenv(name, "")
    if not value.strip():
        raise HTTPException(501, f"Withings requires operator configuration of {name}")
    return value


def withings_connection(db: Database) -> Iterator[WithingsConnection]:
    """Use operator credentials and one dedicated client per account request."""
    client_id = _setting("CLIENT_ID")
    secret = _setting("CLIENT_SECRET")
    redirect = _setting("REDIRECT_URI")
    if not phi_seal_enabled():
        raise HTTPException(501, "Withings requires encrypted storage")
    with httpx.Client(base_url="https://wbsapi.withings.net", trust_env=False) as client:
        yield WithingsConnection(db, client, client_id, secret, redirect)


Connection = Annotated[WithingsConnection, Depends(withings_connection)]


@router.post("/authorize", dependencies=[Depends(require_device_slot)])
def authorize_withings(
    body: WithingsAuthorization, user_id: UserId, connection: Connection
) -> dict[str, str]:
    """Begin a consent-bound browser authorization with one-use state."""
    return {"authorization_url": connection.begin(user_id, body.consent_id)}


@router.post("/callback")
def complete_withings(
    body: WithingsCallback, user_id: UserId, connection: Connection
) -> dict[str, str | bool]:
    """Exchange a browser code for sealed credentials and return connection status."""
    return connection.complete(user_id, body.state, body.code)


@router.post("/sync")
def sync_withings(user_id: UserId, connection: Connection) -> SyncReceipt:
    """Run one bounded import and report progress without credentials or cursor."""
    return connection.sync(user_id)


@router.get("/connection")
def withings_status(user_id: UserId, connection: Connection) -> dict[str, str | bool] | None:
    """Return the caller's local binding without any provider identifiers or credentials."""
    return connection.status(user_id, "withings")


@router.delete("/connection")
def disconnect_withings(user_id: UserId, connection: Connection) -> dict[str, bool]:
    """Disconnect the caller's Withings account without erasing past observations."""
    return {"disconnected": connection.disconnect(user_id)}


async def _raw_body(request: Request) -> tuple[str | None, bytes]:
    """Bound the provider form before parsing any fields."""
    values = request.query_params.getlist("token")
    request.scope["query_string"] = b""
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > 16384:
            raise HTTPException(413, "Withings notification too large")
        body.extend(chunk)
    return (values[0] if len(values) == 1 else None), bytes(body)


@router.head("/webhook")
def verify_withings_webhook(request: Request) -> Response:
    """Acknowledge the availability probe without processing an event."""
    request.scope["query_string"] = b""
    return Response(status_code=200)


@router.post("/webhook")
def withings_webhook(
    delivery: Annotated[tuple[str | None, bytes], Depends(_raw_body)], db: Database
) -> Response:
    """Accept exactly one callback secret and never return its value."""
    if not phi_seal_enabled():
        raise HTTPException(501, "Withings requires encrypted storage")
    try:
        WithingsInbox(db).deliver(*delivery)
    except WithingsWebhookError:
        raise HTTPException(401, "Invalid Withings notification") from None
    return Response(status_code=200)
