# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Auth
"""Bearer token auth middleware."""

from __future__ import annotations

import os
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from fluctara.platform.auth import verify_token

# User IDs with enterprise tier (no quota restrictions).
# Comma-separated in FLUCTARA_ENTERPRISE_USERS env var.
_ENTERPRISE_IDS: frozenset[str] = frozenset(
    uid.strip() for uid in os.environ.get("FLUCTARA_ENTERPRISE_USERS", "").split(",") if uid.strip()
)

EXEMPT_PREFIXES = (
    "/health",
    "/api/v1/auth/",
    # Audio stream is authorised by its own short-lived signed query-param token
    # (HTML5 <audio> cannot send a Bearer header); validated inside the endpoint.
    "/api/v1/stream/audio",
    # Stripe posts webhooks with no bearer token; the request is authenticated by
    # its Stripe-Signature header, verified inside the endpoint.
    "/api/v1/billing/webhook",
    "/api/v1/entrainment/protocols",
    "/api/v1/entrainment/bands",
    "/api/v1/membership/tiers",
    "/api/v1/onboarding/goals",
    "/api/v1/onboarding/contraindications",
    "/api/v1/onboarding/experience-levels",
    "/docs",
    "/redoc",
    "/openapi.json",
    "/static/",
)
# Exact paths that bypass auth (not prefixes).
EXEMPT_EXACT = ("/", "/favicon.ico")
# WebSocket auth is handled per-endpoint via ws.auth.authenticate_ws (query param token)


class AuthMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: Any, secret: str) -> None:
        super().__init__(app)
        self._secret = secret

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.url.path
        if any(path.startswith(p) for p in EXEMPT_PREFIXES) or path in EXEMPT_EXACT:
            return await call_next(request)

        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return JSONResponse({"detail": "Not authenticated"}, status_code=401)

        token = auth[7:]
        result = verify_token(token, self._secret)
        if result is None:
            return JSONResponse({"detail": "Invalid or expired token"}, status_code=401)

        uid = result["user_id"]
        request.state.user_id = uid
        request.state.tier = "enterprise" if uid in _ENTERPRISE_IDS else "free"
        return await call_next(request)
