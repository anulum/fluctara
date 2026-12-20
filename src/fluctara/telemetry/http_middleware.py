# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Metrics Middleware
"""Pure-ASGI middleware recording HTTP RED and WebSocket connection metrics.

Wraps every HTTP request to count it, time it, and track in-flight concurrency
without buffering streaming bodies, and tracks accepted WebSocket connections per
endpoint template. The route *template* (e.g. ``/api/v1/coach/{session_id}/debrief``)
is used as the metric label rather than the raw path so per-request identifiers
cannot explode metric cardinality. Recording runs in a ``finally`` block so a
handler that raises is still counted as a ``500`` and gauges return to zero.
"""

from __future__ import annotations

from collections.abc import MutableMapping
from time import monotonic
from typing import Any

from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from fluctara.telemetry.metrics import MetricsRegistry

#: Route label used when no route matched (404s and the like).
_UNMATCHED = "<unmatched>"


class MetricsMiddleware:
    """Record per-request HTTP RED and active WebSocket metrics into a registry."""

    def __init__(self, app: ASGIApp, *, registry: MetricsRegistry) -> None:
        """Bind the downstream ASGI app and metrics registry.

        Parameters
        ----------
        app : ASGIApp
            Downstream ASGI application.
        registry : MetricsRegistry
            The :class:`MetricsRegistry` to record into.
        """
        self.app = app
        self._registry = registry

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Instrument HTTP requests and WebSocket lifecycles transparently."""
        scope_type = scope["type"]
        if scope_type == "http":
            await self._handle_http(scope, receive, send)
            return
        if scope_type == "websocket":
            await self._handle_websocket(scope, receive, send)
            return
        await self.app(scope, receive, send)

    async def _handle_http(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Time one HTTP request and record its RED metrics even on unhandled exceptions."""
        self._registry.inc_in_flight()
        started = monotonic()
        status = 500

        async def _send_wrapper(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = int(message["status"])
            await send(message)

        try:
            await self.app(scope, receive, _send_wrapper)
        finally:
            self._registry.dec_in_flight()
            self._registry.observe(
                method=str(scope.get("method", "GET")),
                route=_route_label(scope),
                status=status,
                duration_s=monotonic() - started,
            )

    async def _handle_websocket(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Count one WebSocket as active from its accepted handshake until it ends.

        The gauge rises when the application sends ``websocket.accept``. By then the
        router has resolved the endpoint, so the label is the matched route template.
        A handshake that is rejected, or a path that matches no route, never creates an
        endpoint series, and a connection is not counted while it is still negotiating.
        """
        tracked_label: str | None = None

        async def _send_wrapper(message: Message) -> None:
            nonlocal tracked_label
            await send(message)
            if message["type"] == "websocket.accept" and tracked_label is None:
                tracked_label = self._registry.inc_ws_connections(_route_label(scope))

        try:
            await self.app(scope, receive, _send_wrapper)
        finally:
            if tracked_label is not None:
                self._registry.dec_ws_connections(tracked_label)


def _route_label(target: Request | MutableMapping[str, Any]) -> str:
    """Return the matched route template, or a placeholder when unmatched.

    Accepts either an ASGI ``scope`` mapping or a Starlette :class:`Request`
    (used by :mod:`fluctara.telemetry.tracing`). Starlette populates
    ``scope["endpoint"]`` and ``scope["path_params"]`` when a route matches: an
    unmatched request is bucketed as ``<unmatched>``, and each path segment
    equal to a captured value is replaced by ``{name}`` so per-request
    identifiers collapse to one template.
    """
    scope: MutableMapping[str, Any] = target.scope if isinstance(target, Request) else target
    if scope.get("endpoint") is None:
        return _UNMATCHED
    path = str(scope.get("path", ""))
    params: dict[str, Any] = scope.get("path_params") or {}
    if not params:
        return path
    replacements = {str(value): "{" + name + "}" for name, value in params.items()}
    return "/".join(replacements.get(segment, segment) for segment in path.split("/"))
