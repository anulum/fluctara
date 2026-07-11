# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Response Cache
"""Response caching middleware: ETag and Cache-Control for GET endpoints."""

from __future__ import annotations

import hashlib
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response


class ResponseCacheMiddleware(BaseHTTPMiddleware):
    """Add Cache-Control and ETag headers to cacheable GET responses."""

    def __init__(
        self,
        app: Any,
        *,
        max_age: int = 0,
        path_prefix: str | None = None,
        private: bool = True,
    ) -> None:
        super().__init__(app)
        self._max_age = max_age
        self._prefix = path_prefix
        self._private = private

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        response: Response = await call_next(request)

        if request.method != "GET":
            return response
        if self._prefix and not request.url.path.startswith(self._prefix):
            return response
        if response.status_code != 200:
            return response

        body = b""
        # body_iterator is present on StreamingResponse at runtime but is not
        # declared on the base Response type that Starlette annotates here.
        async for chunk in response.body_iterator:  # type: ignore[attr-defined]
            if isinstance(chunk, str):
                chunk = chunk.encode()
            body += chunk

        etag = hashlib.md5(body, usedforsecurity=False).hexdigest()[:16]
        response.headers["ETag"] = f'"{etag}"'

        scope = "private" if self._private else "public"
        if self._max_age > 0:
            response.headers["Cache-Control"] = f"{scope}, max-age={self._max_age}"
        else:
            response.headers["Cache-Control"] = f"{scope}, no-cache"

        client_etag = request.headers.get("if-none-match")
        if client_etag and client_etag.strip('"') == etag:
            return Response(status_code=304, headers={"ETag": f'"{etag}"'})

        from starlette.responses import Response as StarletteResponse

        return StarletteResponse(
            content=body,
            status_code=response.status_code,
            headers=dict(response.headers),
            media_type=response.media_type,
        )
