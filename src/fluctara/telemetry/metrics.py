# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Prometheus Metrics
"""Prometheus metrics registry for the HTTP surface.

Owns a private Prometheus ``CollectorRegistry`` and the HTTP request metrics
(total count, latency histogram, in-flight gauge). When ``prometheus-client`` is
not installed the registry degrades to a no-op so the app runs unchanged; the
:class:`~fluctara.telemetry.http_middleware.MetricsMiddleware` and the
``/metrics`` endpoint are only wired in when metrics are both available and
enabled (``FLUCTARA_METRICS_ENABLED=1``). A private registry per instance keeps
repeated app construction — as in the test suite — free of duplicate-series
collisions with the global default registry.
"""

from __future__ import annotations

from typing import Any

try:
    from prometheus_client import (
        CONTENT_TYPE_LATEST,
        CollectorRegistry,
        Counter,
        Gauge,
        Histogram,
        generate_latest,
    )

    HAS_PROMETHEUS = True
except ImportError:
    HAS_PROMETHEUS = False

#: Metric names, kept as module constants so tests assert on one source.
REQUESTS_TOTAL = "fluctara_http_requests_total"
REQUEST_DURATION = "fluctara_http_request_duration_seconds"
REQUESTS_IN_FLIGHT = "fluctara_http_requests_in_flight"

_PLAIN_TEXT = "text/plain; charset=utf-8"


class MetricsRegistry:
    """Own the HTTP metrics on a private registry, or no-op without the SDK.

    Parameters
    ----------
    registry:
        A Prometheus ``CollectorRegistry`` to register into. Defaults to a fresh
        private registry. Ignored when ``prometheus-client`` is absent.
    """

    def __init__(self, registry: Any = None) -> None:
        self.enabled = HAS_PROMETHEUS
        self._registry: Any = None
        if not self.enabled:
            return
        self._registry = registry if registry is not None else CollectorRegistry()
        self._requests = Counter(
            REQUESTS_TOTAL,
            "Total HTTP requests handled, by method, route template and status.",
            ("method", "route", "status"),
            registry=self._registry,
        )
        self._latency = Histogram(
            REQUEST_DURATION,
            "HTTP request duration in seconds, by method and route template.",
            ("method", "route"),
            registry=self._registry,
        )
        self._in_flight = Gauge(
            REQUESTS_IN_FLIGHT,
            "HTTP requests currently being served.",
            registry=self._registry,
        )

    def inc_in_flight(self) -> None:
        """Increment the in-flight request gauge."""
        if self.enabled:
            self._in_flight.inc()

    def dec_in_flight(self) -> None:
        """Decrement the in-flight request gauge."""
        if self.enabled:
            self._in_flight.dec()

    def observe(self, *, method: str, route: str, status: int, duration_s: float) -> None:
        """Record one completed request.

        Parameters
        ----------
        method:
            HTTP method.
        route:
            Matched route template (not the raw path) to bound cardinality.
        status:
            HTTP status code.
        duration_s:
            Wall-clock duration of the request in seconds.
        """
        if not self.enabled:
            return
        self._requests.labels(method=method, route=route, status=str(status)).inc()
        self._latency.labels(method=method, route=route).observe(duration_s)

    def exposition(self) -> tuple[bytes, str]:
        """Return the Prometheus exposition payload and its content type."""
        if not self.enabled:
            return (b"", _PLAIN_TEXT)
        return (generate_latest(self._registry), CONTENT_TYPE_LATEST)
