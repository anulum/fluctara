# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Validation-Error Responses and JSON Unicode Request Boundary
"""Request-boundary refusal of unpaired surrogates and safe 422 error echoes.

Two layers cooperate so malformed client scalars never surface as ``500``:

1. :class:`JsonUnicodeBoundaryMiddleware` inspects JSON request bodies at the
   innermost ASGI boundary (inside security-header, authentication, rate-limit,
   and capability layers, right before routing) and refuses any unpaired UTF-16
   surrogate code point (``U+D800``–``U+DFFF``) in strings or object keys with a
   standard ``422`` ``string_unicode`` validation error. Without this boundary,
   ``json.loads`` decodes lone ``\\ud800``–``\\udfff`` escapes (and WTF-8 or
   UTF-16/UTF-32 surrogate sequences via Python's ``surrogatepass`` codec) into
   Python ``str`` objects, and Pydantic v2 skips UTF-8 conversion on
   unconstrained ``str``, ``str | None``, container, and ``dict[str, Any]``
   fields — letting unencodable strings reach SQLite and UTF-8 sinks.
2. :func:`validation_error_response` and :func:`json_safe` remain registered as
   the ``RequestValidationError`` handler (defence in depth), replacing non-finite
   floats (``NaN``/``Infinity``) with their string form and any lone surrogate in
   echoed inputs or keys with ``U+FFFD REPLACEMENT CHARACTER`` so every ``422``
   response serialises as strict UTF-8 JSON.

Body-size ceiling across all paths
----------------------------------
``InputValidatorMiddleware`` bounds ``POST``, ``PUT``, and ``PATCH`` text uploads
to ``MAX_BODY_BYTES`` (1 MiB), leaving two gaps: ``DELETE`` (and custom HTTP
methods) are not inspected there, and ``POST /api/v1/studio/experience-bundles/import``
raises the declared limit to ``MAX_EXPERIENCE_BYTES`` when ``Content-Type`` is
``application/zip`` (whose route handler streams to a bounded spool). To ensure
zero unbounded buffering on any inspected path, :class:`JsonUnicodeBoundaryMiddleware`
enforces ``max_body_bytes`` (defaulting to ``MAX_BODY_BYTES`` = 1,048,576 bytes)
directly on both declared ``Content-Length`` headers and accumulated request
chunks before buffering further bytes.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Collection, Iterable
from typing import Any

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from fluctara.middleware.input_validator import MAX_BODY_BYTES

_LONE_SURROGATE = re.compile(f"[{chr(0xD800)}-{chr(0xDFFF)}]")
_REPLACEMENT_CHARACTER = chr(0xFFFD)
_BODY_EXEMPT_METHODS: frozenset[str] = frozenset({"GET", "HEAD", "OPTIONS"})

#: Standard Pydantic v2 ``string_unicode`` message (contains neither ``codec`` nor traceback text).
LONE_SURROGATE_MESSAGE = (
    "Input should be a valid string, unable to parse raw data as a unicode string"
)

#: Derived set of ``(method, path)`` routes whose handlers or dependencies read
#: ``request.body()``, ``request.stream()``, or ``request.form()`` directly
#: (signed provider webhooks verifying raw HMAC bytes, URL-encoded HTML forms,
#: and streamed ZIP archive imports). Pinned by integration AST + router tests.
RAW_BODY_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("POST", "/api/v1/billing/webhook"),
        ("POST", "/api/v1/order-checkout/webhooks/polar"),
        ("POST", "/api/v1/public-purchases/checkout"),
        ("POST", "/api/v1/public-purchases/recover"),
        ("POST", "/api/v1/studio/experience-bundles/import"),
    }
)


class _JsonObject:
    """Container preserving every ``(key, value)`` pair of a decoded JSON object."""

    __slots__ = ("pairs",)

    def __init__(self, pairs: list[tuple[str, Any]]) -> None:
        self.pairs = pairs


def json_safe(value: Any) -> Any:
    """Make an encoded error payload serialisable as strict UTF-8 JSON, recursively.

    Non-finite floats become their string form; lone surrogates in strings and
    keys become U+FFFD. ``json.loads`` joins valid surrogate pairs into one code
    point, so any surrogate left in a decoded string is unpaired. Operates on the
    output of ``jsonable_encoder`` (plain dicts, lists and scalars), so only
    containers, floats and strings need handling.
    """
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, str):
        return _LONE_SURROGATE.sub(_REPLACEMENT_CHARACTER, value)
    if isinstance(value, dict):
        return {json_safe(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    return value


async def validation_error_response(request: Request, exc: Exception) -> JSONResponse:
    """422 handler mirroring FastAPI's default, with a serialisable detail.

    Typed ``(Request, Exception)`` to match ``add_exception_handler``; it is
    only ever registered for ``RequestValidationError``.
    """
    assert isinstance(exc, RequestValidationError)
    detail = json_safe(jsonable_encoder(exc.errors()))
    return JSONResponse(status_code=422, content={"detail": detail})


def _header_value(headers: Iterable[tuple[bytes, bytes]], name: bytes) -> bytes | None:
    """Return the first header value matching lowercase ``name``, or ``None``."""
    for header_name, header_val in headers:
        if header_name.lower() == name:
            return header_val
    return None


def _is_json_content_type(raw_header: bytes | None) -> bool:
    """Return whether ``raw_header`` declares ``application/json`` or ``application/*+json``."""
    if not raw_header:
        return False
    media_type = raw_header.decode("latin-1").split(";", 1)[0].strip().lower()
    if media_type == "application/json":
        return True
    return media_type.startswith("application/") and media_type.endswith("+json")


def lone_surrogate_validation_errors(body: bytes) -> list[dict[str, Any]]:
    """Return Pydantic-shaped ``string_unicode`` error dicts for any lone surrogates in ``body``.

    For UTF-8 payloads, a linear substring scan of the request body already in
    memory skips JSON parsing whenever neither a ``\\ud`` / ``\\uD`` UTF-16 escape
    prefix nor a ``0xED`` WTF-8 surrogate lead byte appears in ``body``. Valid
    surrogate pairs (such as ``"\\ud83d\\ude00"``) join into scalar non-BMP code
    points during ``json.loads`` and produce no errors; malformed JSON or invalid
    encodings return ``[]`` so FastAPI's normal ``json_invalid`` handler answers.
    """
    if not body:
        return []
    encoding = json.detect_encoding(body)
    if (
        encoding in ("utf-8", "utf-8-sig")
        and b"\\ud" not in body
        and b"\\uD" not in body
        and b"\xed" not in body
    ):
        return []
    try:
        parsed = json.loads(body, object_pairs_hook=_JsonObject)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        return []

    errors: list[dict[str, Any]] = []
    stack: list[tuple[tuple[str | int, ...], Any]] = [(("body",), parsed)]
    while stack:
        loc, node = stack.pop()
        if isinstance(node, str):
            if _LONE_SURROGATE.search(node):
                errors.append(
                    {
                        "type": "string_unicode",
                        "loc": loc,
                        "msg": LONE_SURROGATE_MESSAGE,
                        "input": node,
                    }
                )
        elif isinstance(node, _JsonObject):
            for key, item in reversed(node.pairs):
                child_loc = (*loc, key)
                stack.append((child_loc, item))
                stack.append((child_loc, key))
        elif isinstance(node, list):
            for index in range(len(node) - 1, -1, -1):
                stack.append(((*loc, index), node[index]))
    return errors


class JsonUnicodeBoundaryMiddleware:
    """Refuse unpaired UTF-16 surrogates in JSON request bodies before routing.

    Registered as the innermost HTTP middleware so outer layers (CORS, rate
    limits, authentication, security headers, URL compatibility rewrites, and
    capability gates) run first and wrap every ``422`` response. Routes in
    ``raw_body_routes`` bypass inspection so HMAC-verified webhooks and form or
    archive readers see the exact wire bytes.

    After buffering at most ``max_body_bytes`` bytes (linear substring scan on
    the in-memory buffer before any JSON parse), clean bodies are replayed once
    as a single ``http.request`` message and every subsequent ``receive()`` call
    delegates directly to the original ASGI ``receive`` callable so streaming
    responses and ``Request.is_disconnected()`` still observe ``http.disconnect``.
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        max_body_bytes: int = MAX_BODY_BYTES,
        raw_body_routes: Collection[tuple[str, str]] = RAW_BODY_ROUTES,
    ) -> None:
        """Bind the downstream ASGI app, byte ceiling, and raw-body route exclusions."""
        self.app = app
        self._max_body_bytes = max_body_bytes
        self._raw_body_routes = frozenset(raw_body_routes)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Inspect bounded JSON request bodies for lone surrogates and replay clean bytes."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        method: str = scope["method"].upper()
        if method in _BODY_EXEMPT_METHODS or (method, scope["path"]) in self._raw_body_routes:
            await self.app(scope, receive, send)
            return

        headers: Iterable[tuple[bytes, bytes]] = scope.get("headers", ())
        if not _is_json_content_type(_header_value(headers, b"content-type")):
            await self.app(scope, receive, send)
            return

        raw_length = _header_value(headers, b"content-length")
        if raw_length is not None:
            try:
                declared_length = int(raw_length)
            except ValueError:
                await JSONResponse(
                    {"detail": "Invalid Content-Length header"},
                    status_code=400,
                )(scope, receive, send)
                return
            if declared_length < 0:
                await JSONResponse(
                    {"detail": "Invalid Content-Length header"},
                    status_code=400,
                )(scope, receive, send)
                return
            if declared_length > self._max_body_bytes:
                await JSONResponse(
                    {"detail": "Request body too large"},
                    status_code=413,
                )(scope, receive, send)
                return

        chunks: list[bytes] = []
        total_bytes = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":

                async def disconnected_receive() -> Message:
                    return {"type": "http.disconnect"}

                await self.app(scope, disconnected_receive, send)
                return
            chunk: bytes = message.get("body", b"")
            if chunk:
                total_bytes += len(chunk)
                if total_bytes > self._max_body_bytes:
                    await JSONResponse(
                        {"detail": "Request body too large"},
                        status_code=413,
                    )(scope, receive, send)
                    return
                chunks.append(chunk)
            if not message.get("more_body", False):
                break

        body = b"".join(chunks)
        errors = lone_surrogate_validation_errors(body)
        if errors:
            response = await validation_error_response(
                Request(scope), RequestValidationError(errors)
            )
            await response(scope, receive, send)
            return

        replayed = False

        async def replay_receive() -> Message:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay_receive, send)
