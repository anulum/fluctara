# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Current-operation capability policy middleware
"""Apply explicit operation policy without replacing authentication or admission."""

import os
from datetime import UTC, datetime

from starlette.datastructures import MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from fluctara.platform.capability_policy import decide_capability
from fluctara.platform.capability_rollout import resolve_rollout
from fluctara.platform.capability_routes import OPERATION_ROUTES


class CapabilityPolicyMiddleware:
    """Select policy for mapped operations inside authentication and quota guards.

    Existing request, native-runtime and transactional admission checks still
    execute in their owning handlers. Catalogue declarations are never applied
    as retroactive route paywalls; purchased downloads remain independently owned.
    """

    def __init__(self, app: ASGIApp) -> None:
        """Retain the downstream application, with no entitlement cache.

        Parameters
        ----------
        app : ASGIApp
            Inner application preserving operation-specific checks.
        """
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Dispatch exact bindings through their selected current-rights policy.

        Parameters
        ----------
        scope : Scope
            ASGI context already processed by authentication.
        receive : Receive
            Incoming request channel, never consumed here.
        send : Send
            Outgoing channel, annotated with policy and canonical operation ID.
        """
        capability = (
            OPERATION_ROUTES.get((scope["method"], scope["path"]))
            if scope["type"] == "http"
            else None
        )
        if capability is None:
            await self.app(scope, receive, send)
            return
        try:
            rollout = resolve_rollout(os.environ, datetime.now(UTC))
        except ValueError:
            await JSONResponse(
                {"detail": "Capability policy is unavailable"},
                status_code=503,
                headers={"Cache-Control": "no-store"},
            )(scope, receive, send)
            return
        decision = decide_capability(capability, None)
        if decision.effect != "allow":
            await JSONResponse(
                {"detail": decision.reason},
                status_code=403 if decision.effect == "deny" else 503,
                headers={"Cache-Control": "no-store"},
            )(scope, receive, send)
            return

        async def annotated_send(message: Message) -> None:
            """Add the rollout version and capability ID to the response headers only."""
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["X-Capability-Policy"] = rollout.policy_version
                headers["X-Capability-Id"] = decision.capability
            await send(message)

        await self.app(scope, receive, annotated_send)
