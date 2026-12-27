# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Security Headers
"""Security headers middleware: CSP, HSTS, X-Frame-Options, etc."""

from __future__ import annotations

from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "X-XSS-Protection": "0",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}

HSTS_HEADER = "Strict-Transport-Security"
HSTS_VALUE = "max-age=63072000; includeSubDomains; preload"

CSP_HEADER = "Content-Security-Policy"
CSP_DEFAULT = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "font-src 'self'; "
    "connect-src 'self' ws: wss:; "
    "frame-ancestors 'none'"
)
# Swagger UI loads JS/CSS from cdn.jsdelivr.net — relax CSP for /docs.
CSP_DOCS = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "img-src 'self' data: https://fastapi.tiangolo.com; "
    "font-src 'self' https://cdn.jsdelivr.net; "
    "connect-src 'self'; "
    "frame-ancestors 'none'"
)
_DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")

#: The headers of a page that is answered before the request reaches the middleware below.
PAGE_HEADERS = {**SECURITY_HEADERS, HSTS_HEADER: HSTS_VALUE, CSP_HEADER: CSP_DEFAULT}


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Inject security headers into every response."""

    def __init__(self, app: Any, *, enable_hsts: bool = True, csp: str | None = None) -> None:
        """Configure response policies, optional HSTS and the default CSP."""
        super().__init__(app)
        self._enable_hsts = enable_hsts
        self._csp = csp or CSP_DEFAULT

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        """Apply security headers to the response returned by the downstream handler.

        Preserve a route's explicit referrer policy and use the
        documentation CSP on the interactive API documentation routes.
        """
        response: Response = await call_next(request)
        for name, value in SECURITY_HEADERS.items():
            if name == "Referrer-Policy" and name in response.headers:
                continue
            response.headers[name] = value
        if self._enable_hsts:
            response.headers[HSTS_HEADER] = HSTS_VALUE
        # Relax CSP for Swagger/ReDoc so CDN scripts load.
        if any(request.scope["path"].startswith(p) for p in _DOCS_PATHS):
            response.headers[CSP_HEADER] = CSP_DOCS
        else:
            response.headers[CSP_HEADER] = self._csp
        return response
