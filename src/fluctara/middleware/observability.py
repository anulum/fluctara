# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Observability
"""Request-observability middleware: request ID injection + structured access logging."""

from __future__ import annotations

import time
import uuid

import structlog
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

logger = structlog.get_logger("fluctara.access")

REQUEST_ID_HEADER = "X-Request-ID"
_BEARER_PATH_PREFIXES = (
    "/api/v1/public-purchases/access-link/",
    "/api/v1/public-purchases/downloads/",
)


def _safe_path(path: str) -> str:
    """Redact bearer credentials carried in purpose-built URL path segments."""

    for prefix in _BEARER_PATH_PREFIXES:
        if path.startswith(prefix):
            return f"{prefix}[REDACTED]"
    return path


class RequestIDMiddleware(BaseHTTPMiddleware):
    """Attach a unique request ID to every request/response cycle."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        rid = request.headers.get(REQUEST_ID_HEADER) or uuid.uuid4().hex[:16]
        request.state.request_id = rid
        response: Response = await call_next(request)
        response.headers[REQUEST_ID_HEADER] = rid
        return response


class AccessLogMiddleware(BaseHTTPMiddleware):
    """Log method, path, status, and duration for every request."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        start = time.monotonic()
        response: Response = await call_next(request)
        elapsed_ms = (time.monotonic() - start) * 1000
        rid = getattr(request.state, "request_id", "-")
        logger.info(
            "request",
            method=request.method,
            path=_safe_path(request.url.path),
            status=response.status_code,
            duration_ms=round(elapsed_ms, 1),
            request_id=rid,
        )
        return response
