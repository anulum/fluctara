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
OPERATIONAL_SIGNALS_TOTAL = "fluctara_operational_signals_total"
OPERATIONAL_ALERTS_OPENED_TOTAL = "fluctara_operational_alerts_opened_total"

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

        if not self.enabled:
            return
        self._operational_signals.labels(
            domain=domain,
            signal=signal,
            outcome=outcome,
        ).inc()
        if alert_opened:
            self._operational_alerts.labels(domain=domain, severity=severity).inc()
