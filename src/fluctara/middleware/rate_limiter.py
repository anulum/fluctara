# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Rate Limiter
"""Per-IP rate limiting middleware with sliding window."""

from __future__ import annotations

import time
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response


class RateLimiterMiddleware(BaseHTTPMiddleware):
    """Sliding-window rate limiter. Tracks per-IP request timestamps in memory.

    ``path_prefix`` may be a single prefix or a tuple of prefixes; a tuple
    shares ONE per-IP budget across all its prefixes (one instance = one
    bucket map), which is the intent when several route families form a
    single abuse surface (e.g. the native and compat helpful-vote routes).
    """

    def __init__(
        self,
        app: Any,
        *,
        requests_per_window: int = 120,
        window_seconds: int = 60,
        path_prefix: str | tuple[str, ...] | None = None,
        trusted_proxies: frozenset[str] | None = None,
    ) -> None:
        super().__init__(app)
        self._max = requests_per_window
        self._window = window_seconds
        self._prefix = path_prefix
        self._trusted_proxies = trusted_proxies or frozenset()
        self._buckets: dict[str, list[float]] = {}
        self._last_sweep = 0.0

    def _sweep(self, now: float) -> None:
        """Drop buckets for IPs with no hits left inside the window, so the map
        stays bounded by the number of *active* clients instead of growing with
        every distinct IP ever seen (a memory-exhaustion vector)."""
        cutoff = now - self._window
        stale = [ip for ip, hits in self._buckets.items() if not any(t > cutoff for t in hits)]
        for ip in stale:
            del self._buckets[ip]
        self._last_sweep = now

    def _client_ip(self, request: Request) -> str:
        direct_ip = request.client.host if request.client else "unknown"
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded and direct_ip in self._trusted_proxies:
            return forwarded.split(",")[0].strip()
        return direct_ip

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        if self._prefix and not request.url.path.startswith(self._prefix):
            return await call_next(request)

        ip = self._client_ip(request)
        now = time.monotonic()
        # Periodically evict idle clients so memory tracks active IPs, not all-time.
        if now - self._last_sweep >= self._window:
            self._sweep(now)
        hits = self._buckets.setdefault(ip, [])
        cutoff = now - self._window
        hits[:] = [t for t in hits if t > cutoff]

        if len(hits) >= self._max:
            retry_after = int(self._window - (now - hits[0])) + 1
            return JSONResponse(
                {"detail": "Rate limit exceeded"},
                status_code=429,
                headers={"Retry-After": str(retry_after)},
            )

        hits.append(now)
        response: Response = await call_next(request)
        remaining = max(0, self._max - len(hits))
        response.headers["X-RateLimit-Limit"] = str(self._max)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        return response
