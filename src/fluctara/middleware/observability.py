# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Observability
"""Request-observability middleware: request ID injection + structured access logging."""

from __future__ import annotations

import re
import secrets
import time
import uuid

import structlog
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

logger = structlog.get_logger("fluctara.access")

REQUEST_ID_HEADER = "X-Request-ID"
TRACEPARENT_HEADER = "traceparent"
# version, trace-id, parent-id, flags. All-zero ids are not a trace.
_TRACEPARENT = re.compile(r"^[\da-f]{2}-([\da-f]{32})-([\da-f]{16})-([\da-f]{2})$")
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


def accept_traceparent(header: str | None) -> tuple[str, str]:
    """Return the trace id to continue and the ``traceparent`` to emit.

    A valid incoming header keeps its trace id and flags. Anything else starts
    a new trace. The emitted parent id is this request's span.
    """
    parsed = _TRACEPARENT.fullmatch(header.strip().lower()) if header else None
    if parsed is None or parsed.group(1) == "0" * 32 or parsed.group(2) == "0" * 16:
        trace_id = secrets.token_hex(16)
        flags = "01"
    else:
        trace_id = parsed.group(1)
        flags = parsed.group(3)
    span_id = secrets.token_hex(8)
    return trace_id, f"00-{trace_id}-{span_id}-{flags}"


class TraceparentMiddleware(BaseHTTPMiddleware):
    """Accept a W3C ``traceparent``, emit one, and put the trace id on log lines."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        """Bind the trace id for every log written while the request runs."""
        trace_id, emitted = accept_traceparent(request.headers.get(TRACEPARENT_HEADER))
        request.state.trace_id = trace_id
        structlog.contextvars.bind_contextvars(trace_id=trace_id)
        try:
            response = await call_next(request)
            response.headers[TRACEPARENT_HEADER] = emitted
            return response
        finally:
            structlog.contextvars.unbind_contextvars("trace_id")


class RequestIDMiddleware(BaseHTTPMiddleware):
    """Propagate a request ID through the request and response."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        """Use the supplied request ID or generate one, then echo it in the response.

        Store the ID on request state before calling the downstream handler.
        """
        rid = request.headers.get(REQUEST_ID_HEADER) or uuid.uuid4().hex[:16]
        request.state.request_id = rid
        response: Response = await call_next(request)
        response.headers[REQUEST_ID_HEADER] = rid
        return response


class AccessLogMiddleware(BaseHTTPMiddleware):
    """Log method, safe path, status and duration for completed requests."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        """Log the completed HTTP response and its elapsed time.

        Include the request ID and redact bearer credentials carried in
        designated URL path segments before writing the log.
        """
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
