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
import weakref
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar, cast

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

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


def resolve_client_network(request: Request, trusted_proxies: frozenset[str]) -> str:
    """Return the client network a request is counted against.

    Behind a trusted proxy the client is the nearest ``X-Forwarded-For`` hop that is
    not itself a trusted proxy, read from the right: hops to its left were supplied by
    the client and can be anything. Without a trusted proxy the header is ignored.

    Parameters
    ----------
    request : Request
        The incoming request.
    trusted_proxies : frozenset[str]
        Addresses allowed to supply ``X-Forwarded-For``. An empty set ignores the header.

    Returns
    -------
    str
        Network attributed to the requesting client.
    """
    direct_ip = request.client.host if request.client else "unknown"
    forwarded = request.headers.get("x-forwarded-for")
    if not forwarded or direct_ip not in trusted_proxies:
        return client_network(direct_ip)
    hops = [hop.strip() for hop in forwarded.split(",") if hop.strip()]
    for hop in reversed(hops):
        if hop not in trusted_proxies:
            return client_network(hop)
    return client_network(hops[0] if hops else direct_ip)


@dataclass(frozen=True)
class RateLimitPolicy:
    """One sliding-window budget inside the single process limiter.

    ``refusal`` builds the answer of a page that people read; other routes answer with JSON.
    """

    requests_per_window: int
    window_seconds: int
    namespace: str = "default"
    global_requests_per_window: int | None = None
    path_prefix: str | tuple[str, ...] | None = None
    exact_paths: frozenset[str] = field(default_factory=frozenset)
    excluded_paths: frozenset[str] = field(default_factory=frozenset)
    methods: frozenset[str] = field(default_factory=frozenset)
    refusal: Callable[[], Response] | None = None


class RateLimiterMiddleware:
    """Pure-ASGI sliding-window limiter. One instance holds every budget.

    Process-local observations live on that instance for the life of the app.
    :meth:`reset_all_local_buckets` drops them between tests. A shared counter
    store is left untouched, and the configured windows stay as they are.

    ``path_prefix`` may be a single prefix or a tuple of prefixes; a tuple
    shares ONE per-IP budget across all its prefixes (one policy = one
    bucket map), which is the intent when several route families form a
    single abuse surface (e.g. the native and compat helpful-vote routes).
    ``exact_paths`` limits only complete path matches, and ``methods`` can
    restrict the same budget to selected HTTP methods.
    ``excluded_paths`` bypasses only exact paths with their own admission policy.

    ``global_requests_per_window`` adds one budget shared by every client IP
    reaching this policy. When ``counter_store`` is omitted both
    budgets stay in-memory and process-local; passing a shared
    :class:`~fluctara.middleware.shared_counters.SharedCounterStore` enforces one
    budget across all worker processes under ``namespace``.
    """

    _live: ClassVar[weakref.WeakSet[RateLimiterMiddleware]] = weakref.WeakSet()

    def __init__(
        self,
        app: ASGIApp,
        *,
        policies: tuple[RateLimitPolicy, ...] | None = None,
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

        The window is measured in seconds. One instance keeps every policy.
        A single-policy call still accepts the historical keyword arguments.
        """
        self.app = app
        if policies is None:
            policies = (
                RateLimitPolicy(
                    requests_per_window=requests_per_window,
                    global_requests_per_window=global_requests_per_window,
                    window_seconds=window_seconds,
                    path_prefix=path_prefix,
                    exact_paths=exact_paths or frozenset(),
                    excluded_paths=excluded_paths,
                    methods=frozenset(method.upper() for method in (methods or frozenset())),
                    namespace=namespace,
                ),
            )
        self._policies = policies
        self._trusted_proxies = trusted_proxies or frozenset()
        self._counter_store = counter_store
        self._states: dict[str, dict[str, Any]] = {}
        RateLimiterMiddleware._live.add(self)

    def reset_local_buckets(self) -> None:
        """Forget this instance's process-local observations.

        Every policy namespace is cleared. Shared counter-store rows and the
        configured limits are not changed.
        """
        self._states.clear()

    @classmethod
    def reset_all_local_buckets(cls) -> None:
        """Clear process-local buckets on every limiter that is still alive."""
        for limiter in list(cls._live):
            limiter.reset_local_buckets()

    @property
    def _buckets(self) -> dict[str, list[float]]:
        """Buckets of the historical single policy, for the idle-sweep test."""
        buckets = self._state(self._policies[0].namespace)["buckets"]
        return cast("dict[str, list[float]]", buckets)

    def _state(self, namespace: str) -> dict[str, Any]:
        """Return the mutable client buckets, global timestamps and sweep time for one namespace."""
        return self._states.setdefault(namespace, {"buckets": {}, "global": [], "sweep": 0.0})

    def _sweep(self, now: float) -> None:
        """Drop client buckets whose observations have all expired."""
        policy = self._policies[0]
        state = self._state(policy.namespace)
        cutoff = now - policy.window_seconds
        buckets: dict[str, list[float]] = state["buckets"]
        stale = [ip for ip, hits in buckets.items() if not any(t > cutoff for t in hits)]
        for ip in stale:
            del buckets[ip]
        state["sweep"] = now

    def _client_ip(self, request: Request) -> str:
        """Return the client network a request is counted against."""
        return resolve_client_network(request, self._trusted_proxies)

    def _matches(self, request: Request, policy: RateLimitPolicy) -> bool:
        """Apply path exclusions before checking the prefix or exact path and allowed methods."""
        path: str = request.scope["path"]  # what the router matches, unlike ``request.url``
        if path in policy.excluded_paths:
            return False
        prefix_matches = policy.path_prefix is not None and path.startswith(policy.path_prefix)
        exact_matches = path in policy.exact_paths
        if (policy.path_prefix or policy.exact_paths) and not (prefix_matches or exact_matches):
            return False
        return not policy.methods or request.method.upper() in policy.methods

    @staticmethod
    def _refusal(policy: RateLimitPolicy, retry_after: int, scope_name: str) -> Response:
        """Build the 429 answer with the retry delay and the exhausted limit scope."""
        response = (
            JSONResponse({"detail": "Rate limit exceeded"})
            if policy.refusal is None
            else policy.refusal()
        )
        response.status_code = 429
        response.headers["retry-after"] = str(retry_after)
        response.headers["x-ratelimit-scope"] = scope_name
        return response

    def _memory_decision(
        self, policy: RateLimitPolicy, ip: str
    ) -> tuple[bool, int, str, list[tuple[bytes, bytes]]]:
        """Check the local sliding windows and record only admitted requests.

        Expire old hits before testing the client limit and then the optional
        global limit. A refusal carries a retry delay in seconds and the scope
        that blocked admission. An admission carries the remaining budgets
        after counting this request.
        """
        now = time.monotonic()
        state = self._state(policy.namespace)
        if now - state["sweep"] >= policy.window_seconds:
            cutoff = now - policy.window_seconds
            buckets: dict[str, list[float]] = state["buckets"]
            stale = [key for key, hits in buckets.items() if not any(t > cutoff for t in hits)]
            for key in stale:
                del buckets[key]
            state["sweep"] = now
        hits: list[float] = state["buckets"].setdefault(ip, [])
        cutoff = now - policy.window_seconds
        hits[:] = [stamp for stamp in hits if stamp > cutoff]
        global_hits: list[float] = state["global"]
        global_hits[:] = [stamp for stamp in global_hits if stamp > cutoff]
        if len(hits) >= policy.requests_per_window:
            return False, int(policy.window_seconds - (now - hits[0])) + 1, "client", []
        if (
            policy.global_requests_per_window is not None
            and len(global_hits) >= policy.global_requests_per_window
        ):
            return False, int(policy.window_seconds - (now - global_hits[0])) + 1, "global", []
        hits.append(now)
        if policy.global_requests_per_window is not None:
            global_hits.append(now)
        headers = [
            (b"x-ratelimit-limit", str(policy.requests_per_window).encode()),
            (
                b"x-ratelimit-remaining",
                str(max(0, policy.requests_per_window - len(hits))).encode(),
            ),
        ]
        if policy.global_requests_per_window is not None:
            headers.append(
                (b"x-ratelimit-global-limit", str(policy.global_requests_per_window).encode())
            )
            headers.append(
                (
                    b"x-ratelimit-global-remaining",
                    str(max(0, policy.global_requests_per_window - len(global_hits))).encode(),
                )
            )
        return True, 0, "client", headers

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Admit one HTTP request through the first matching policy.

        Non-HTTP scopes pass through. A refusal is a 429 and does not read the body.
        """
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        chosen: RateLimitPolicy | None = None
        for policy in self._policies:
            if self._matches(request, policy):
                chosen = policy
                break
        if chosen is None:
            await self.app(scope, receive, send)
            return
        ip = self._client_ip(request)
        if self._counter_store is not None:
            decision = await run_in_threadpool(
                self._counter_store.check_rate_limit,
                namespace=chosen.namespace,
                client_key=ip,
                limit=chosen.requests_per_window,
                global_limit=chosen.global_requests_per_window,
                window_seconds=chosen.window_seconds,
            )
            if not decision.allowed:
                refused = self._refusal(
                    chosen, decision.retry_after, decision.limited_scope or "client"
                )
                await refused(scope, receive, send)
                return
            extra = [
                (b"x-ratelimit-limit", str(chosen.requests_per_window).encode()),
                (b"x-ratelimit-remaining", str(decision.remaining).encode()),
            ]
            if (
                chosen.global_requests_per_window is not None
                and decision.global_remaining is not None
            ):
                extra.append(
                    (b"x-ratelimit-global-limit", str(chosen.global_requests_per_window).encode())
                )
                extra.append(
                    (b"x-ratelimit-global-remaining", str(decision.global_remaining).encode())
                )
        else:
            allowed, retry_after, scope_name, extra = self._memory_decision(chosen, ip)
            if not allowed:
                await self._refusal(chosen, retry_after, scope_name)(scope, receive, send)
                return

        async def send_limited(message: Message) -> None:
            """Append the budget headers and relay body frames unchanged."""
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers.extend(extra)
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_limited)
