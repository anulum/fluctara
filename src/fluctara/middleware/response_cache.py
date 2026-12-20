# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Response Cache
"""Pure-ASGI response caching middleware: ETag and Cache-Control for small GET responses.

Streaming responses (unknown-length chunked responses of any media type, audio,
video, event streams, binary/archive downloads, and ``Content-Disposition:
attachment`` responses), responses declaring a ``Content-Length`` above
``max_cache_bytes``, and responses opting out with ``Cache-Control: no-store``
or already carrying an ``ETag``, as well as any multi-chunk response (``more_body=True``,
even with an accurate small ``Content-Length``), bypass buffering immediately and stream directly
to the client with strictly bounded memory.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence

from starlette.types import ASGIApp, Message, Receive, Scope, Send

#: Maximum response body size (bytes) eligible for ETag hashing and conditional 304.
DEFAULT_MAX_CACHE_BYTES: int = 1_048_576  # 1 MiB

#: Media-type prefixes that always stream straight through without buffering.
DEFAULT_BYPASS_MEDIA_PREFIXES: tuple[str, ...] = (
    "audio/",
    "video/",
    "text/event-stream",
    "application/octet-stream",
    "application/zip",
)

_ENTITY_HEADERS_OMITTED_ON_304: frozenset[bytes] = frozenset(
    {b"content-length", b"content-type", b"content-encoding", b"content-range"}
)


def _header_values(headers: list[tuple[bytes, bytes]], name: bytes) -> list[bytes]:
    """Return all header values matching lowercase ASCII ``name``."""
    return [value for key, value in headers if key.lower() == name]


def _normalize_etag_token(raw: str) -> str:
    """Strip surrounding whitespace, optional weak prefix ``W/``, and double quotes."""
    token = raw.strip()
    if token.startswith(("W/", "w/")):
        token = token[2:].strip()
    return token.strip('"')


def _if_none_match_matches(header_value: str | None, etag_hex: str) -> bool:
    """Return True when ``If-None-Match`` matches ``etag_hex`` per RFC 9110 §13.1.2."""
    if not header_value:
        return False
    for candidate in header_value.split(","):
        cleaned = candidate.strip()
        if cleaned == "*" or _normalize_etag_token(cleaned) == etag_hex:
            return True
    return False


def _should_bypass_on_start(
    headers: list[tuple[bytes, bytes]],
    *,
    max_cache_bytes: int,
    bypass_media_prefixes: tuple[str, ...],
) -> bool:
    """Return True when response headers require immediate streaming passthrough.

    Any response lacking a valid non-negative ``Content-Length`` within
    ``max_cache_bytes`` (including unknown-length chunked streams of unlisted
    media types) bypasses buffering immediately so chunks flush to the client
    before the producer completes.
    """
    if _header_values(headers, b"etag"):
        return True

    for raw_cc in _header_values(headers, b"cache-control"):
        directives = {part.strip().lower() for part in raw_cc.decode("latin-1").split(",")}
        if "no-store" in directives:
            return True

    for raw_cd in _header_values(headers, b"content-disposition"):
        disposition = raw_cd.decode("latin-1").split(";", 1)[0].strip().lower()
        if disposition == "attachment":
            return True

    for raw_te in _header_values(headers, b"transfer-encoding"):
        if "chunked" in raw_te.decode("latin-1").lower():
            return True

    for raw_ct in _header_values(headers, b"content-type"):
        media_type = raw_ct.decode("latin-1").split(";", 1)[0].strip().lower()
        if any(media_type.startswith(prefix) for prefix in bypass_media_prefixes):
            return True

    content_lengths = _header_values(headers, b"content-length")
    if not content_lengths:
        # Unknown-length responses (e.g. StreamingResponse without Content-Length)
        # must stream straight through immediately without waiting for completion.
        return True

    try:
        declared = int(content_lengths[0].decode("ascii").strip())
    except UnicodeDecodeError, ValueError:
        return True
    return declared < 0 or declared > max_cache_bytes


def _replace_or_append_header(
    headers: list[tuple[bytes, bytes]],
    name: bytes,
    value: bytes,
) -> list[tuple[bytes, bytes]]:
    """Return a copy of ``headers`` with ``name`` set once, preserving all other duplicates."""
    target = name.lower()
    updated = [(k, v) for k, v in headers if k.lower() != target]
    updated.append((name, value))
    return updated


class ResponseCacheMiddleware:
    """Add ``Cache-Control`` and ``ETag`` headers to small cacheable GET responses.

    Implemented as a pure ASGI middleware so large or streaming responses (such as
    WAV/FLAC audio exports, SSE feeds, and unknown-length chunked streams of any
    media type) never allocate a ``BaseHTTPMiddleware`` body wrapper or hold chunks
    before the producer finishes.
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        max_age: int = 0,
        path_prefix: str | None = None,
        private: bool = True,
        max_cache_bytes: int = DEFAULT_MAX_CACHE_BYTES,
        bypass_media_prefixes: Sequence[str] = DEFAULT_BYPASS_MEDIA_PREFIXES,
    ) -> None:
        """Configure caching bounds and streaming-bypass policies."""
        if max_age < 0:
            raise ValueError(f"max_age must be >= 0, got {max_age}")
        if max_cache_bytes < 1:
            raise ValueError(f"max_cache_bytes must be >= 1, got {max_cache_bytes}")
        self.app = app
        self._max_age = max_age
        self._prefix = path_prefix
        self._private = private
        self._max_cache_bytes = max_cache_bytes
        self._bypass_media_prefixes = tuple(p.lower() for p in bypass_media_prefixes)

    def _cache_control_value(self) -> bytes:
        """Build the ``Cache-Control`` header value for cacheable responses."""
        scope = "private" if self._private else "public"
        if self._max_age > 0:
            return f"{scope}, max-age={self._max_age}".encode("ascii")
        return f"{scope}, no-cache".encode("ascii")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Proxy ASGI traffic, streaming large/unknown-length responses directly."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if scope.get("method") != "GET":
            await self.app(scope, receive, send)
            return
        path = str(scope.get("path", ""))
        if self._prefix and not path.startswith(self._prefix):
            await self.app(scope, receive, send)
            return

        req_headers: list[tuple[bytes, bytes]] = list(scope.get("headers", ()))
        inm_values = _header_values(req_headers, b"if-none-match")
        client_if_none_match = inm_values[0].decode("latin-1") if inm_values else None

        start_message: Message | None = None
        passthrough = False

        async def caching_send(message: Message) -> None:
            """Hold eligible headers until the first body frame determines cacheability.

            Stream multi-frame and oversized bodies through immediately. For a
            single bounded body, compute its ETag and send an empty 304 when
            the client already has that representation.
            """
            nonlocal start_message, passthrough

            msg_type = message["type"]
            if msg_type == "http.response.start":
                status_code = int(message.get("status", 500))
                raw_headers: list[tuple[bytes, bytes]] = list(message.get("headers", ()))
                if status_code != 200 or _should_bypass_on_start(
                    raw_headers,
                    max_cache_bytes=self._max_cache_bytes,
                    bypass_media_prefixes=self._bypass_media_prefixes,
                ):
                    passthrough = True
                    await send(message)
                    return
                start_message = {
                    "type": "http.response.start",
                    "status": status_code,
                    "headers": raw_headers,
                }
                return

            if msg_type != "http.response.body":
                await send(message)
                return

            if passthrough or start_message is None:
                await send(message)
                return

            chunk = bytes(message.get("body", b""))
            more_body = bool(message.get("more_body", False))

            if more_body or len(chunk) > self._max_cache_bytes:
                passthrough = True
                await send(start_message)
                start_message = None
                await send({"type": "http.response.body", "body": chunk, "more_body": more_body})
                return

            body = chunk
            etag_hex = hashlib.sha256(body).hexdigest()[:16]
            etag_value = f'"{etag_hex}"'.encode("ascii")

            headers = list(start_message["headers"])
            headers = _replace_or_append_header(headers, b"etag", etag_value)
            if not _header_values(headers, b"cache-control"):
                headers = _replace_or_append_header(
                    headers, b"cache-control", self._cache_control_value()
                )

            if _if_none_match_matches(client_if_none_match, etag_hex):
                not_modified_headers = [
                    (k, v) for k, v in headers if k.lower() not in _ENTITY_HEADERS_OMITTED_ON_304
                ]
                await send(
                    {
                        "type": "http.response.start",
                        "status": 304,
                        "headers": not_modified_headers,
                    }
                )
                await send({"type": "http.response.body", "body": b"", "more_body": False})
                return

            headers = _replace_or_append_header(
                headers, b"content-length", str(len(body)).encode("ascii")
            )
            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": headers,
                }
            )
            await send({"type": "http.response.body", "body": body, "more_body": False})

        await self.app(scope, receive, caching_send)
