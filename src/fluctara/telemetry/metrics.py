# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Prometheus Metrics
"""Prometheus metrics registry for HTTP, WebSocket, export and database health.

Owns a private Prometheus ``CollectorRegistry`` and the service-health metrics
(HTTP RED rate/errors/duration, in-flight requests, active WebSocket connections
and backpressure drops, export queue depth and worker utilisation, database pool
utilisation and checkout wait histogram, and low-cardinality operational signals).
When ``prometheus-client`` is not installed the registry degrades to a no-op so
the app runs unchanged; :class:`~fluctara.telemetry.http_middleware.MetricsMiddleware`
and the ``/metrics`` endpoint are only wired in when metrics are both available
and enabled (``FLUCTARA_METRICS_ENABLED=1``). A private registry per instance
keeps repeated app construction free of duplicate-series collisions. A hard
route-cardinality ceiling and a finite method vocabulary prevent dynamic or
hostile paths and method tokens from expanding ``/metrics`` without bound.
"""

from __future__ import annotations

import math
import threading
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from prometheus_client import (
        CONTENT_TYPE_LATEST,
        CollectorRegistry,
        Counter,
        Gauge,
        Histogram,
        generate_latest,
    )
else:
    try:
        from prometheus_client import (
            CONTENT_TYPE_LATEST,
            CollectorRegistry,
            Counter,
            Gauge,
            Histogram,
            generate_latest,
        )
    except ImportError:
        CONTENT_TYPE_LATEST = None
        CollectorRegistry = None
        Counter = None
        Gauge = None
        Histogram = None
        generate_latest = None

HAS_PROMETHEUS = CONTENT_TYPE_LATEST is not None

#: Metric names, kept as module constants so tests assert on one source.
REQUESTS_TOTAL = "fluctara_http_requests_total"
REQUEST_DURATION = "fluctara_http_request_duration_seconds"
REQUESTS_IN_FLIGHT = "fluctara_http_requests_in_flight"
OPERATIONAL_SIGNALS_TOTAL = "fluctara_operational_signals_total"
OPERATIONAL_ALERTS_OPENED_TOTAL = "fluctara_operational_alerts_opened_total"
WS_CONNECTIONS_ACTIVE = "fluctara_ws_connections_active"
WS_DROPPED_MESSAGES_TOTAL = "fluctara_ws_dropped_messages_total"
EXPORT_QUEUE_DEPTH = "fluctara_export_queue_depth"
EXPORT_WORKERS_ACTIVE = "fluctara_export_workers_active"
EXPORT_WORKERS_CAPACITY = "fluctara_export_workers_capacity"
DB_POOL_CHECKED_OUT = "fluctara_db_pool_checked_out"
DB_POOL_OVERFLOW = "fluctara_db_pool_overflow"
DB_POOL_WAIT_SECONDS = "fluctara_db_pool_wait_seconds"

#: Maximum distinct route/endpoint templates retained before folding into overflow.
MAX_TRACKED_ROUTES = 512
#: Label used when tracked route cardinality reaches ``max_routes``.
ROUTE_OVERFLOW_LABEL = "<overflow>"
#: HTTP methods recorded under their own label (the RFC 9110 methods and ``PATCH``).
HTTP_METHODS: frozenset[str] = frozenset(
    {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "TRACE", "CONNECT"}
)
#: Label recorded for any request method outside :data:`HTTP_METHODS`.
METHOD_OTHER_LABEL = "OTHER"

_DB_WAIT_BUCKETS = (0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)
_PLAIN_TEXT = "text/plain; charset=utf-8"


def _require_int(value: int, name: str) -> int:
    """Validate that ``value`` is a true integer and not a ``bool``."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    return value


def _clamp_duration(duration_s: float, name: str = "duration_s") -> float:
    """Validate a finite numeric duration in seconds and clamp negative drift to ``0.0``."""
    if (
        isinstance(duration_s, bool)
        or not isinstance(duration_s, int | float)
        or not math.isfinite(duration_s)
    ):
        raise ValueError(f"{name} must be a finite number")
    return max(0.0, float(duration_s))


class MetricsRegistry:
    """Own the service-health metrics on a private registry, or no-op without the SDK."""

    def __init__(self, registry: Any = None, *, max_routes: int = MAX_TRACKED_ROUTES) -> None:
        """Initialise the metrics registry or degrade to a no-op without the SDK.

        Parameters
        ----------
        registry : Any
            A Prometheus ``CollectorRegistry`` to register into. Defaults to a fresh
            private registry. Ignored when ``prometheus-client`` is absent.
        max_routes : int
            Maximum distinct route/endpoint templates tracked individually before
            folding extra labels into :data:`ROUTE_OVERFLOW_LABEL`.

        Raises
        ------
        ValueError
            The configured route capacity is less than one.
        """
        if _require_int(max_routes, "max_routes") < 1:
            raise ValueError("max_routes must be >= 1")
        self.enabled = HAS_PROMETHEUS
        self._max_routes = max_routes
        self._label_lock = threading.Lock()
        self._seen_routes: set[str] = set()
        self._seen_ws_endpoints: set[str] = set()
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
        self._operational_signals = Counter(
            OPERATIONAL_SIGNALS_TOTAL,
            "Privacy-minimised operational signals by bounded domain, signal and outcome.",
            ("domain", "signal", "outcome"),
            registry=self._registry,
        )
        self._operational_alerts = Counter(
            OPERATIONAL_ALERTS_OPENED_TOTAL,
            "Operational incidents that created a durable local page.",
            ("domain", "severity"),
            registry=self._registry,
        )
        self._ws_connections = Gauge(
            WS_CONNECTIONS_ACTIVE,
            "Active WebSocket connections by bounded endpoint template.",
            ("endpoint",),
            registry=self._registry,
        )
        self._ws_dropped = Counter(
            WS_DROPPED_MESSAGES_TOTAL,
            "Outbound WebSocket frames dropped under per-connection queue backpressure.",
            ("endpoint",),
            registry=self._registry,
        )
        self._export_queue_depth = Gauge(
            EXPORT_QUEUE_DEPTH,
            "Queued Studio export jobs waiting for dispatch.",
            registry=self._registry,
        )
        self._export_workers_active = Gauge(
            EXPORT_WORKERS_ACTIVE,
            "Studio export jobs currently executing.",
            registry=self._registry,
        )
        self._export_workers_capacity = Gauge(
            EXPORT_WORKERS_CAPACITY,
            "Configured concurrent Studio export worker capacity.",
            registry=self._registry,
        )
        self._db_pool_checked_out = Gauge(
            DB_POOL_CHECKED_OUT,
            "ORM database pool connections currently checked out.",
            registry=self._registry,
        )
        self._db_pool_overflow = Gauge(
            DB_POOL_OVERFLOW,
            "ORM database pool overflow connections currently open.",
            registry=self._registry,
        )
        self._db_pool_wait = Histogram(
            DB_POOL_WAIT_SECONDS,
            "Time spent waiting to acquire an ORM database pool connection in seconds.",
            buckets=_DB_WAIT_BUCKETS,
            registry=self._registry,
        )

    def _bound_label(self, label: str, seen: set[str]) -> str:
        """Return ``label`` within ``_max_routes``, folding excess distinct labels."""
        with self._label_lock:
            if label in seen:
                return label
            if len(seen) < self._max_routes:
                seen.add(label)
                return label
            return ROUTE_OVERFLOW_LABEL

    def inc_in_flight(self) -> None:
        """Increment the in-flight request gauge."""
        if self.enabled:
            self._in_flight.inc()

    def dec_in_flight(self) -> None:
        """Decrement the in-flight request gauge."""
        if self.enabled:
            self._in_flight.dec()

    def observe(self, *, method: str, route: str, status: int, duration_s: float) -> None:
        """Record one completed HTTP request with bounded method and route cardinality.

        Parameters
        ----------
        method : str
            Request method as received. A method outside :data:`HTTP_METHODS`, including
            a lower-case spelling, is recorded as :data:`METHOD_OTHER_LABEL`, so arbitrary
            client method tokens cannot add series.
        route : str
            Matched route template (not the raw path) to bound cardinality.
        status : int
            HTTP status code.
        duration_s : float
            Wall-clock duration of the request in seconds.

        Raises
        ------
        ValueError
            The status is outside the HTTP range from 100 to 599.
        """
        checked_status = _require_int(status, "status")
        if checked_status < 100 or checked_status > 599:
            raise ValueError("status must be an HTTP status code between 100 and 599")
        clamped_duration = _clamp_duration(duration_s)
        if not self.enabled:
            return
        bounded_method = method if method in HTTP_METHODS else METHOD_OTHER_LABEL
        bounded_route = self._bound_label(route, self._seen_routes)
        self._requests.labels(
            method=bounded_method, route=bounded_route, status=str(checked_status)
        ).inc()
        self._latency.labels(method=bounded_method, route=bounded_route).observe(clamped_duration)

    def inc_ws_connections(self, endpoint: str) -> str:
        """Increment active WebSocket connections for ``endpoint`` and return its bounded label."""
        if not self.enabled:
            return endpoint
        bounded = self._bound_label(endpoint, self._seen_ws_endpoints)
        self._ws_connections.labels(endpoint=bounded).inc()
        return bounded

    def dec_ws_connections(self, endpoint: str) -> None:
        """Decrement active WebSocket connections for a previously tracked ``endpoint``."""
        if self.enabled:
            self._ws_connections.labels(endpoint=endpoint).dec()

    def inc_ws_dropped_messages(self, endpoint: str, count: int = 1) -> None:
        """Record ``count`` dropped outbound WebSocket frames on ``endpoint``."""
        checked_count = _require_int(count, "count")
        if not self.enabled or checked_count <= 0:
            return
        bounded = self._bound_label(endpoint, self._seen_ws_endpoints)
        self._ws_dropped.labels(endpoint=bounded).inc(checked_count)

    def set_export_utilisation(
        self,
        *,
        queue_depth: int,
        workers_active: int,
        workers_capacity: int,
    ) -> None:
        """Publish point-in-time Studio export queue depth and worker utilisation."""
        checked_depth = _require_int(queue_depth, "queue_depth")
        checked_active = _require_int(workers_active, "workers_active")
        checked_capacity = _require_int(workers_capacity, "workers_capacity")
        if not self.enabled:
            return
        self._export_queue_depth.set(max(0, checked_depth))
        self._export_workers_active.set(max(0, checked_active))
        self._export_workers_capacity.set(max(0, checked_capacity))

    def set_db_pool_state(self, *, checked_out: int, overflow: int) -> None:
        """Publish current ORM pool checked-out and overflow connection counts."""
        checked_active = _require_int(checked_out, "checked_out")
        checked_overflow = _require_int(overflow, "overflow")
        if not self.enabled:
            return
        self._db_pool_checked_out.set(max(0, checked_active))
        self._db_pool_overflow.set(max(0, checked_overflow))

    def observe_db_pool_wait(self, duration_s: float) -> None:
        """Record one ORM pool connection acquisition wait time in seconds."""
        clamped_duration = _clamp_duration(duration_s)
        if not self.enabled:
            return
        self._db_pool_wait.observe(clamped_duration)

    def snapshot(self) -> dict[str, float] | None:
        """Return the recorded request totals, or ``None`` when nothing is recording.

        The totals are read back from the registry's own samples, so they count exactly the
        requests the middleware observed: ``requests`` is every completed request,
        ``server_errors`` those answered with a 5xx status, and ``duration_sum`` with
        ``duration_count`` are the histogram's accumulated seconds and observations.
        """
        if not self.enabled:
            return None
        totals = {"requests": 0.0, "server_errors": 0.0, "duration_sum": 0.0, "duration_count": 0.0}
        # prometheus-client strips a trailing ``_total`` from a counter's name and appends it
        # back on the sample, so the counter's samples carry the constant name unchanged.
        for metric in self._registry.collect():
            for sample in metric.samples:
                if sample.name == REQUESTS_TOTAL:
                    totals["requests"] += sample.value
                    if sample.labels.get("status", "").startswith("5"):
                        totals["server_errors"] += sample.value
                elif sample.name == f"{REQUEST_DURATION}_sum":
                    totals["duration_sum"] += sample.value
                elif sample.name == f"{REQUEST_DURATION}_count":
                    totals["duration_count"] += sample.value
        return totals

    def exposition(self) -> tuple[bytes, str]:
        """Return the Prometheus exposition payload and its content type."""
        if not self.enabled:
            return (b"", _PLAIN_TEXT)
        return (generate_latest(self._registry), CONTENT_TYPE_LATEST)

    def record_operational(
        self,
        *,
        domain: str,
        signal: str,
        outcome: str,
        severity: str,
        alert_opened: bool,
    ) -> None:
        """Project one controlled durable signal into low-cardinality metrics."""
        if not isinstance(alert_opened, bool):
            raise ValueError("alert_opened must be a boolean")
        if not self.enabled:
            return
        self._operational_signals.labels(
            domain=domain,
            signal=signal,
            outcome=outcome,
        ).inc()
        if alert_opened:
            self._operational_alerts.labels(domain=domain, severity=severity).inc()
