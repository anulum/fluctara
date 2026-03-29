# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Bearer token auth middleware."""

from __future__ import annotations

from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from fluctara.platform.auth import verify_token

EXEMPT_PREFIXES = ("/health", "/api/v1/auth/", "/docs", "/openapi.json")
# WebSocket auth is handled per-endpoint via ws.auth.authenticate_ws (query param token)


class AuthMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: Any, secret: str) -> None:
        super().__init__(app)
        self._secret = secret

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.url.path
        if any(path.startswith(p) for p in EXEMPT_PREFIXES):
            return await call_next(request)

        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return JSONResponse({"detail": "Not authenticated"}, status_code=401)

        token = auth[7:]
        result = verify_token(token, self._secret)
        if result is None:
            return JSONResponse({"detail": "Invalid or expired token"}, status_code=401)

        request.state.user_id = result["user_id"]
        return await call_next(request)
