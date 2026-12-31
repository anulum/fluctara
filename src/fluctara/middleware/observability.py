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
from starlette.datastructures import URL, Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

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


class TraceparentMiddleware:
    """Accept a W3C ``traceparent``, emit one, and put the trace id on log lines."""

    def __init__(self, app: ASGIApp) -> None:
        """Wrap the downstream application."""
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Bind the trace id for every log written while the request runs."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        trace_id, emitted = accept_traceparent(Headers(scope=scope).get(TRACEPARENT_HEADER))
        scope.setdefault("state", {})["trace_id"] = trace_id

        async def traced_send(message: Message) -> None:
            """Name the span of this request in the response."""
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)[TRACEPARENT_HEADER] = emitted
            await send(message)

        structlog.contextvars.bind_contextvars(trace_id=trace_id)
        try:
            await self.app(scope, receive, traced_send)
        finally:
            structlog.contextvars.unbind_contextvars("trace_id")


class RequestIDMiddleware:
    """Propagate a request ID through the request and response."""

    def __init__(self, app: ASGIApp) -> None:
        """Wrap the downstream application."""
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Use the supplied request ID or generate one, then echo it in the response.

        Store the ID on request state before calling the downstream handler.
        """
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        rid = Headers(scope=scope).get(REQUEST_ID_HEADER) or uuid.uuid4().hex[:16]
        scope.setdefault("state", {})["request_id"] = rid

        async def identified_send(message: Message) -> None:
            """Echo the request ID with the response headers."""
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = rid
            await send(message)

        await self.app(scope, receive, identified_send)


class AccessLogMiddleware:
    """Log method, safe path, status and duration of every answered request."""

    def __init__(self, app: ASGIApp) -> None:
        """Wrap the downstream application."""
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Log the response and the time that passed until its headers were ready.

        Include the request ID and redact bearer credentials carried in
        designated URL path segments before writing the log.
        """
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        start = time.monotonic()

        async def logged_send(message: Message) -> None:
            """Write one line when the response starts."""
            if message["type"] == "http.response.start":
                logger.info(
                    "request",
                    method=scope["method"],
                    # The parsed address drops tabs and line breaks, which could forge a line.
                    path=_safe_path(URL(scope=scope).path),
                    status=message["status"],
                    duration_ms=round((time.monotonic() - start) * 1000, 1),
                    request_id=scope.get("state", {}).get("request_id", "-"),
                )
            await send(message)

        await self.app(scope, receive, logged_send)
