# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Rate Limiter
"""Per-IP and aggregate rate limiting middleware with sliding windows."""

from __future__ import annotations

import ipaddress
import time
from typing import TYPE_CHECKING, Any

from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

if TYPE_CHECKING:
    from fluctara.middleware.shared_counters import SharedCounterStore


def client_network(host: str | None) -> str:
    """Return the network a client is budgeted under.

    One subscriber usually holds a whole IPv6 /64 and can rotate addresses inside it, so
    IPv6 clients are grouped by /64; IPv4 clients by address, IPv4-mapped IPv6 as IPv4.

    Parameters
    ----------
    host : str | None
        Client address as the server sees it.

    Returns
    -------
    str
        The IPv4 address, the IPv6 /64 network, or ``"unknown"`` when the value is
        missing or not an IP address.
    """
    if not host:
        return "unknown"
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return "unknown"
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return str(address.ipv4_mapped)
        return str(ipaddress.IPv6Network((address, 64), strict=False))
    return str(address)


class RateLimiterMiddleware(BaseHTTPMiddleware):
    """Sliding-window rate limiter with per-IP and optional aggregate budgets.

    ``path_prefix`` may be a single prefix or a tuple of prefixes; a tuple
    shares ONE per-IP budget across all its prefixes (one instance = one
    bucket map), which is the intent when several route families form a
    single abuse surface (e.g. the native and compat helpful-vote routes).
    ``exact_paths`` limits only complete path matches, and ``methods`` can
    restrict the same budget to selected HTTP methods.
    ``excluded_paths`` bypasses only exact paths with their own admission policy.

    ``global_requests_per_window`` adds one budget shared by every client IP
    reaching this middleware instance. When ``counter_store`` is omitted both
    budgets stay in-memory and process-local; passing a shared
    :class:`~fluctara.middleware.shared_counters.SharedCounterStore` enforces one
    budget across all worker processes under ``namespace``.
    """

    def __init__(
        self,
        app: Any,
        *,
        requests_per_window: int = 120,
        global_requests_per_window: int | None = None,
        window_seconds: int = 60,
        path_prefix: str | tuple[str, ...] | None = None,
        exact_paths: frozenset[str] | None = None,
        excluded_paths: frozenset[str] = frozenset(),
        methods: frozenset[str] | None = None,
        trusted_proxies: frozenset[str] | None = None,
        counter_store: SharedCounterStore | None = None,
        namespace: str = "default",
    ) -> None:
        """Set the sliding window, request scope and optional shared budget.

        The window is measured in seconds. This middleware instance
        keeps independent process-local observations for its clients.
        """
        super().__init__(app)
        self._max = requests_per_window
        self._global_max = global_requests_per_window
        self._window = window_seconds
        self._prefix = path_prefix
        self._exact_paths = exact_paths or frozenset()
        self._excluded_paths = excluded_paths
        self._methods = frozenset(method.upper() for method in (methods or frozenset()))
        self._trusted_proxies = trusted_proxies or frozenset()
        self._counter_store = counter_store
        self._namespace = namespace
        self._buckets: dict[str, list[float]] = {}
        self._global_hits: list[float] = []
        self._last_sweep = 0.0

    def _sweep(self, now: float) -> None:
        """Drop client buckets whose observations have all expired."""
        cutoff = now - self._window
        stale = [ip for ip, hits in self._buckets.items() if not any(t > cutoff for t in hits)]
        for ip in stale:
            del self._buckets[ip]
        self._last_sweep = now

    def _client_ip(self, request: Request) -> str:
        """Return the client network a request is counted against.

        Behind a trusted proxy the client is the nearest ``X-Forwarded-For`` hop that is
        not itself a trusted proxy, read from the right: hops to its left were supplied by
        the client and can be anything. Without a trusted proxy the header is ignored.
        """
        direct_ip = request.client.host if request.client else "unknown"
        forwarded = request.headers.get("x-forwarded-for")
        if not forwarded or direct_ip not in self._trusted_proxies:
            return client_network(direct_ip)
        hops = [hop.strip() for hop in forwarded.split(",") if hop.strip()]
        for hop in reversed(hops):
            if hop not in self._trusted_proxies:
                return client_network(hop)
        return client_network(hops[0] if hops else direct_ip)

    def _limited_response(self, hits: list[float], now: float, scope: str) -> JSONResponse:
        retry_after = int(self._window - (now - hits[0])) + 1
        return self._refusal_response(retry_after, scope)

    def _refusal_response(self, retry_after: int, scope: str) -> JSONResponse:
        return JSONResponse(
            {"detail": "Rate limit exceeded"},
            status_code=429,
            headers={
                "Retry-After": str(retry_after),
                "X-RateLimit-Scope": scope,
            },
        )

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        """Admit a matched request within its client and shared allowances.

        Successful admissions receive limit and remaining-count headers.
        Exhausted allowances return 429 with a Retry-After header.
        """
        if request.url.path in self._excluded_paths:
            return await call_next(request)
        prefix_matches = self._prefix is not None and request.url.path.startswith(self._prefix)
        exact_matches = request.url.path in self._exact_paths
        if (self._prefix or self._exact_paths) and not (prefix_matches or exact_matches):
            return await call_next(request)
        if self._methods and request.method.upper() not in self._methods:
            return await call_next(request)

        ip = self._client_ip(request)
        if self._counter_store is not None:
            decision = await run_in_threadpool(
                self._counter_store.check_rate_limit,
                namespace=self._namespace,
                client_key=ip,
                limit=self._max,
                global_limit=self._global_max,
                window_seconds=self._window,
            )
            if not decision.allowed:
                return self._refusal_response(
                    decision.retry_after,
                    decision.limited_scope or "client",
                )
            response: Response = await call_next(request)
            response.headers["X-RateLimit-Limit"] = str(self._max)
            response.headers["X-RateLimit-Remaining"] = str(decision.remaining)
            if self._global_max is not None and decision.global_remaining is not None:
                response.headers["X-RateLimit-Global-Limit"] = str(self._global_max)
                response.headers["X-RateLimit-Global-Remaining"] = str(decision.global_remaining)
            return response

        now = time.monotonic()
        # Periodically evict idle clients so memory tracks active IPs, not all-time.
        if now - self._last_sweep >= self._window:
            self._sweep(now)
        hits = self._buckets.setdefault(ip, [])
        cutoff = now - self._window
        hits[:] = [t for t in hits if t > cutoff]
        self._global_hits[:] = [t for t in self._global_hits if t > cutoff]

        if len(hits) >= self._max:
            return self._limited_response(hits, now, "client")
        if self._global_max is not None and len(self._global_hits) >= self._global_max:
            return self._limited_response(self._global_hits, now, "global")

        hits.append(now)
        if self._global_max is not None:
            self._global_hits.append(now)
        response = await call_next(request)
        remaining = max(0, self._max - len(hits))
        response.headers["X-RateLimit-Limit"] = str(self._max)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        if self._global_max is not None:
            response.headers["X-RateLimit-Global-Limit"] = str(self._global_max)
            response.headers["X-RateLimit-Global-Remaining"] = str(
                max(0, self._global_max - len(self._global_hits))
            )
        return response
