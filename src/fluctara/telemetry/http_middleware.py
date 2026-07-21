# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Metrics Middleware
"""ASGI middleware that records HTTP metrics into a :class:`MetricsRegistry`.

Wraps every request to count it, time it, and track in-flight concurrency. The
route *template* (e.g. ``/api/v1/coach/{session_id}/debrief``) is used as the
metric label rather than the raw path, so per-request identifiers cannot explode
metric cardinality. Recording happens in a ``finally`` block so a request that
raises is still counted as a ``500`` rather than vanishing from the metrics.
"""

from __future__ import annotations

from time import monotonic
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from fluctara.telemetry.metrics import MetricsRegistry

#: Route label used when no route matched (404s and the like).
_UNMATCHED = "<unmatched>"


class MetricsMiddleware(BaseHTTPMiddleware):
    """Record per-request Prometheus metrics into a registry.

    Parameters
    ----------
    registry:
        The :class:`MetricsRegistry` to record into.
    """

    def __init__(self, app: Any, *, registry: MetricsRegistry) -> None:
        super().__init__(app)
        self._registry = registry

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        """Time the request and record its outcome, even when it raises."""
        self._registry.inc_in_flight()
        started = monotonic()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            self._registry.dec_in_flight()
            self._registry.observe(
                method=request.method,
                route=_route_label(request),
                status=status,
                duration_s=monotonic() - started,
            )


def _route_label(request: Request) -> str:
    """Return the matched route template, or a placeholder when unmatched.

    Starlette does not expose the matched ``Route`` on the request scope, so the
    template is reconstructed from the path and its captured parameters: an
    unmatched request (no ``endpoint``) is bucketed as ``<unmatched>``, and each
    path segment equal to a captured value is replaced by ``{name}`` so
    per-request identifiers collapse to one template. Segment-wise matching
    avoids rewriting a coincidental substring (e.g. the ``v1`` in a prefix).
    """
    if request.scope.get("endpoint") is None:
        return _UNMATCHED
    path: str = request.scope.get("path", "")
    params: dict[str, Any] = request.scope.get("path_params") or {}
    if not params:
        return path
    replacements = {str(value): "{" + name + "}" for name, value in params.items()}
    return "/".join(replacements.get(segment, segment) for segment in path.split("/"))
