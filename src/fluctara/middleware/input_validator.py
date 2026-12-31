# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Input Validator
"""Input validation middleware: reject oversized bodies and suspicious payloads.

The SQL check looks for injection structure (``UNION SELECT``, a stacked statement
after ``;``, a quote followed by a tautology or a comment, ``DROP``/``ALTER``/
``TRUNCATE TABLE``), not for SQL words: ordinary text such as "select a song from
the list" or "update the settings" passes. Queries are parameterised throughout;
this is defence in depth, not the injection control.

Rust path: _contains_suspicious → py_contains_suspicious (same patterns, compiled once).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import TYPE_CHECKING

from starlette.requests import ClientDisconnect, Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

if TYPE_CHECKING:
    from fluctara_engine import py_contains_suspicious as _rust_suspicious
else:
    try:
        from fluctara_engine import py_contains_suspicious as _rust_suspicious
    except ImportError:
        _rust_suspicious = None

_HAS_RUST = _rust_suspicious is not None

MAX_BODY_BYTES = 1_048_576  # 1 MB

_SCRIPT_TAG = re.compile(r"<\s*script", re.IGNORECASE)
_EVENT_HANDLER = re.compile(r"\bon\w+\s*=", re.IGNORECASE)
#: Injection structure only; kept identical to the Rust ``SQL_INJECTION`` pattern.
SQL_INJECTION_PATTERN = (
    r"\bUNION\s+(?:ALL\s+)?SELECT\b"
    r"|;\s*(?:DROP|DELETE|ALTER|INSERT|UPDATE|TRUNCATE|CREATE)\b"
    r"|'\s*(?:OR|AND)\s+(?:'?\w+'?\s*=\s*'?\w+|TRUE\b)"
    r"|\b(?:DROP|ALTER|TRUNCATE)\s+TABLE\b"
    r"|'\s*(?:--|/\*)"
)
_SQL_INJECTION = re.compile(SQL_INJECTION_PATTERN, re.IGNORECASE)


async def _read_body_within(request: Request, limit: int) -> bytes | None:
    """Read the request body, stopping as soon as it exceeds ``limit`` bytes.

    A chunked body declares no length, so reading it whole before checking would let
    one request hold an unbounded amount of memory. If the peer disconnects, the stream
    propagates ClientDisconnect and no partial body is returned.

    Parameters
    ----------
    request : Request
        Incoming request whose stream has not been read.
    limit : int
        Largest accepted body in bytes.

    Returns
    -------
    bytes | None
        The whole body, or ``None`` once more than ``limit`` bytes arrived.
    """
    chunks: list[bytes] = []
    received = 0
    async for chunk in request.stream():
        received += len(chunk)
        if received > limit:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def _replayed(body: bytes, receive: Receive) -> Receive:
    """Return a ``receive`` that gives the scanned body once and then the live connection."""
    waiting: list[Message] = [{"type": "http.request", "body": body, "more_body": False}]

    async def replay() -> Message:
        """Hand over the body first; afterwards only a disconnect can still arrive."""
        return waiting.pop() if waiting else await receive()

    return replay


def _contains_suspicious(text: str) -> str | None:
    """Return the first rejection reason from the native or Python scanner, or None."""
    if _HAS_RUST:
        result: str | None = _rust_suspicious(text)
        return result
    if _SCRIPT_TAG.search(text):
        return "HTML script tags not allowed"
    if _EVENT_HANDLER.search(text):
        return "HTML event handlers not allowed"
    if _SQL_INJECTION.search(text):
        return "Suspicious SQL pattern detected"
    return None


class InputValidatorMiddleware:
    """Reject requests with oversized bodies or XSS/injection patterns."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        max_body_bytes: int = MAX_BODY_BYTES,
        streamed_zip_paths: Mapping[str, int] | None = None,
    ) -> None:
        """Bind text-body limits and exact ZIP routes whose handlers bound streamed bytes."""
        self.app = app
        self._max_body_bytes = max_body_bytes
        self._streamed_zip_paths = dict(streamed_zip_paths or {})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Answer a refused input, or hand the request on with the body that was scanned."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        checked = await self._check(Request(scope, receive))
        if isinstance(checked, Response):
            await checked(scope, receive, send)
            return
        await self.app(scope, receive if checked is None else _replayed(checked, receive), send)

    async def _check(self, request: Request) -> Response | bytes | None:
        """Bound declared uploads and scan text before handing exact ZIP routes to their owner.

        Parameters
        ----------
        request : Request
            Original HTTP request, including its declared method, path and media type.

        Returns
        -------
        Response | bytes | None
            A fixed input refusal, the whole body that was read, or ``None`` when the body
            stays unread for its route, which owns the streamed ZIP limits. A peer
            disconnect during the bounded read ends processing with internal
            status 499, without forwarding any prefix to the route.
        """
        has_body_headers = (
            "content-length" in request.headers or "transfer-encoding" in request.headers
        )
        if request.method in ("POST", "PUT", "PATCH", "DELETE") or has_body_headers:
            content_type = request.headers.get("content-type", "").lower()
            media_type = content_type.split(";", 1)[0].strip()
            streamed_limit = (
                self._streamed_zip_paths.get(request.scope["path"])
                if request.method == "POST" and media_type == "application/zip"
                else None
            )
            declared_limit = self._max_body_bytes if streamed_limit is None else streamed_limit
            content_length = request.headers.get("content-length")
            if content_length:
                try:
                    declared_length = int(content_length)
                except ValueError:
                    return JSONResponse(
                        {"detail": "Invalid Content-Length header"},
                        status_code=400,
                    )
                if declared_length > declared_limit:
                    return JSONResponse(
                        {"detail": "Request body too large"},
                        status_code=413,
                    )

            if streamed_limit is None:
                try:
                    body = await _read_body_within(request, self._max_body_bytes)
                except ClientDisconnect:
                    return Response(status_code=499)
                if body is None:
                    return JSONResponse(
                        {"detail": "Request body too large"},
                        status_code=413,
                    )
                if "json" in content_type or "form" in content_type:
                    reason = _contains_suspicious(body.decode("utf-8", errors="replace"))
                    if reason:
                        return JSONResponse({"detail": reason}, status_code=400)
                return body
        return None
