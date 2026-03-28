# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Input validation middleware: reject oversized bodies and suspicious payloads."""

from __future__ import annotations

import re
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

MAX_BODY_BYTES = 1_048_576  # 1 MB

_SCRIPT_TAG = re.compile(r"<\s*script", re.IGNORECASE)
_EVENT_HANDLER = re.compile(r"\bon\w+\s*=", re.IGNORECASE)
_SQL_INJECTION = re.compile(
    r"(\b(UNION|SELECT|INSERT|UPDATE|DELETE|DROP|ALTER)\b.*\b(FROM|INTO|TABLE|SET)\b)",
    re.IGNORECASE,
)


def _contains_suspicious(text: str) -> str | None:
    if _SCRIPT_TAG.search(text):
        return "HTML script tags not allowed"
    if _EVENT_HANDLER.search(text):
        return "HTML event handlers not allowed"
    if _SQL_INJECTION.search(text):
        return "Suspicious SQL pattern detected"
    return None


class InputValidatorMiddleware(BaseHTTPMiddleware):
    """Reject requests with oversized bodies or XSS/injection patterns."""

    def __init__(self, app: Any, *, max_body_bytes: int = MAX_BODY_BYTES) -> None:
        super().__init__(app)
        self._max_body_bytes = max_body_bytes

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.method in ("POST", "PUT", "PATCH"):
            content_length = request.headers.get("content-length")
            if content_length and int(content_length) > self._max_body_bytes:
                return JSONResponse(
                    {"detail": "Request body too large"},
                    status_code=413,
                )

            content_type = request.headers.get("content-type", "")
            if "json" in content_type or "form" in content_type:
                body = await request.body()
                if len(body) > self._max_body_bytes:
                    return JSONResponse(
                        {"detail": "Request body too large"},
                        status_code=413,
                    )
                reason = _contains_suspicious(body.decode("utf-8", errors="replace"))
                if reason:
                    return JSONResponse({"detail": reason}, status_code=400)

        response: Response = await call_next(request)
        return response
