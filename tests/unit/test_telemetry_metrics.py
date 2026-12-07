# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Prometheus Metrics
"""Tests for the Prometheus metrics registry.

Covers the enabled path (counter/histogram/gauge recording, the exposition
payload and content type) and the no-op degradation when ``prometheus-client``
is absent (constructing with ``HAS_PROMETHEUS`` flipped off, so every method is
a safe no-op and the exposition is empty). The enabled tests skip when the
optional SDK is not installed; the disabled test always runs.
"""

from __future__ import annotations

import pytest

from fluctara.telemetry import metrics as metrics_module
from fluctara.telemetry.metrics import (
    DB_POOL_CHECKED_OUT,
    DB_POOL_OVERFLOW,
    DB_POOL_WAIT_SECONDS,
    EXPORT_QUEUE_DEPTH,
    EXPORT_WORKERS_ACTIVE,
    EXPORT_WORKERS_CAPACITY,
    HAS_PROMETHEUS,
    METHOD_OTHER_LABEL,
    OPERATIONAL_ALERTS_OPENED_TOTAL,
    OPERATIONAL_SIGNALS_TOTAL,
    REQUEST_DURATION,
    REQUESTS_IN_FLIGHT,
    REQUESTS_TOTAL,
    ROUTE_OVERFLOW_LABEL,
    WS_CONNECTIONS_ACTIVE,
    WS_DROPPED_MESSAGES_TOTAL,
    MetricsRegistry,
)
from tests.unit._module_copy import fresh_copy


class TestDisabled:
    """Verify no-op degradation when ``prometheus-client`` is unavailable."""

    def test_no_op_without_sdk(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Importing without ``prometheus_client`` degrades every recorder and export to no-ops."""
        absent = fresh_copy(metrics_module, monkeypatch, modules={"prometheus_client": None})
        assert absent.HAS_PROMETHEUS is False
        absent_registry = absent.MetricsRegistry()
        assert absent_registry.enabled is False
        absent_registry.inc_in_flight()
        absent_registry.dec_in_flight()
        absent_registry.observe(method="GET", route="/x", status=200, duration_s=0.1)
        assert absent_registry.inc_ws_connections("/ws/group") == "/ws/group"
        absent_registry.dec_ws_connections("/ws/group")
        absent_registry.inc_ws_dropped_messages("/ws/group", 2)
        absent_registry.set_export_utilisation(queue_depth=1, workers_active=1, workers_capacity=2)
        absent_registry.set_db_pool_state(checked_out=1, overflow=0)
        absent_registry.observe_db_pool_wait(0.05)
        absent_registry.record_operational(
            domain="queue",
            signal="backlog",
            outcome="degraded",
            severity="warning",
            alert_opened=True,
        )
        assert absent_registry.exposition() == (b"", "text/plain; charset=utf-8")
        assert absent_registry.snapshot() is None

        monkeypatch.setattr(metrics_module, "HAS_PROMETHEUS", False)
        registry = MetricsRegistry()
        assert registry.enabled is False
        # None of these touch prometheus symbols or raise.
        registry.inc_in_flight()
        registry.dec_in_flight()
        registry.observe(method="GET", route="/x", status=200, duration_s=0.1)
        registry.record_operational(
            domain="queue",
            signal="backlog",
            outcome="degraded",
            severity="warning",
            alert_opened=True,
        )
        payload, content_type = registry.exposition()
        assert payload == b""
        assert "text/plain" in content_type
        # Nothing is recording, so there are no totals to report — not totals of zero.
        assert registry.snapshot() is None

    def test_service_health_recorders_are_no_ops_without_sdk(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """WebSocket, export and pool recorders accept calls and record nothing without the SDK."""
        monkeypatch.setattr(metrics_module, "HAS_PROMETHEUS", False)
        registry = MetricsRegistry(max_routes=1)
        assert registry.inc_ws_connections("/ws/group") == "/ws/group"
        assert registry.inc_ws_connections("/ws/other") == "/ws/other"
        registry.dec_ws_connections("/ws/group")
        registry.inc_ws_dropped_messages("/ws/group", 3)
        registry.set_export_utilisation(queue_depth=2, workers_active=1, workers_capacity=4)
        registry.set_db_pool_state(checked_out=1, overflow=0)
        registry.observe_db_pool_wait(0.25)
        assert registry.exposition()[0] == b""

    def test_route_ceiling_must_admit_at_least_one_route(self) -> None:
        """A route ceiling below one is refused before any registry is built."""
        with pytest.raises(ValueError, match="max_routes must be >= 1"):
            MetricsRegistry(max_routes=0)


@pytest.mark.skipif(not HAS_PROMETHEUS, reason="prometheus-client not installed")
class TestEnabled:
    """Verify Prometheus metrics recording and exposition when the SDK is installed."""

    def test_enabled_flag(self) -> None:
        """A newly created registry reports ``enabled=True`` when the SDK is present."""
        assert MetricsRegistry().enabled is True

    def test_snapshot_reads_back_the_recorded_requests(self) -> None:
        """``snapshot()`` aggregates total requests, 5xx counts and duration histogram totals."""
        registry = MetricsRegistry()
        registry.observe(method="GET", route="/x", status=200, duration_s=0.01)
        registry.observe(method="GET", route="/x", status=500, duration_s=0.03)
        registry.record_operational(
            domain="queue",
            signal="backlog",
            outcome="degraded",
            severity="warning",
            alert_opened=True,
        )
        registry.record_operational(
            domain="queue",
            signal="backlog",
            outcome="recovered",
            severity="info",
            alert_opened=False,
        )
        totals = registry.snapshot()
        assert totals is not None
        assert totals["requests"] == 2.0
        assert totals["server_errors"] == 1.0
        assert totals["duration_count"] == 2.0
        assert totals["duration_sum"] == pytest.approx(0.04)

    def test_observe_counts_and_times(self) -> None:
        """``observe()`` increments request counters and records latency samples."""
        registry = MetricsRegistry()
        registry.observe(method="GET", route="/x", status=200, duration_s=0.01)
        registry.observe(method="GET", route="/x", status=200, duration_s=0.02)
        text = registry.exposition()[0].decode()
        assert REQUESTS_TOTAL in text
        assert 'method="GET"' in text
        assert 'route="/x"' in text
        assert 'status="200"' in text
        assert f'{REQUESTS_TOTAL}{{method="GET",route="/x",status="200"}} 2.0' in text
        assert REQUEST_DURATION in text

    def test_in_flight_gauge(self) -> None:
        """In-flight increments and decrements reflect active request concurrency."""
        registry = MetricsRegistry()
        registry.inc_in_flight()
        registry.inc_in_flight()
        registry.dec_in_flight()
        text = registry.exposition()[0].decode()
        assert f"{REQUESTS_IN_FLIGHT} 1.0" in text

    def test_operational_projection_has_only_bounded_labels(self) -> None:
        """Operational signals and opened alerts publish under bounded low-cardinality labels."""
        registry = MetricsRegistry()
        registry.record_operational(
            domain="webhook",
            signal="failed",
            outcome="failed",
            severity="critical",
            alert_opened=True,
        )
        text = registry.exposition()[0].decode()
        assert OPERATIONAL_SIGNALS_TOTAL in text
        assert 'domain="webhook",outcome="failed",signal="failed"' in text
        assert OPERATIONAL_ALERTS_OPENED_TOTAL in text
        assert 'domain="webhook",severity="critical"' in text

    def test_exposition_content_type(self) -> None:
        """``exposition()`` returns raw bytes paired with a Prometheus text content type."""
        registry = MetricsRegistry()
        payload, content_type = registry.exposition()
        assert isinstance(payload, bytes)
        assert "text/plain" in content_type

    def test_route_and_method_labels_stay_bounded(self) -> None:
        """Routes past the ceiling fold into overflow and unknown methods into ``OTHER``."""
        registry = MetricsRegistry(max_routes=2)
        for route in ("/a", "/b", "/c", "/a"):
            registry.observe(method="GET", route=route, status=200, duration_s=0.01)
        registry.observe(method="BREW", route="/a", status=405, duration_s=0.01)
        registry.observe(method="get", route="/a", status=405, duration_s=0.01)
        text = registry.exposition()[0].decode()
        assert f'{REQUESTS_TOTAL}{{method="GET",route="/a",status="200"}} 2.0' in text
        assert f'{REQUESTS_TOTAL}{{method="GET",route="/b",status="200"}} 1.0' in text
        overflow = f'route="{ROUTE_OVERFLOW_LABEL}",status="200"'
        assert f'{REQUESTS_TOTAL}{{method="GET",{overflow}}} 1.0' in text
        assert 'route="/c"' not in text
        other = f'{REQUESTS_TOTAL}{{method="{METHOD_OTHER_LABEL}",route="/a",status="405"}} 2.0'
        assert other in text
        assert "BREW" not in text and 'method="get"' not in text

    def test_websocket_gauge_and_drop_counter_use_bounded_endpoints(self) -> None:
        """Active connections rise and fall per endpoint, drops add up, extra endpoints fold."""
        registry = MetricsRegistry(max_routes=1)
        assert registry.inc_ws_connections("/ws/group") == "/ws/group"
        assert registry.inc_ws_connections("/ws/group") == "/ws/group"
        assert registry.inc_ws_connections("/ws/other") == ROUTE_OVERFLOW_LABEL
        registry.dec_ws_connections("/ws/group")
        registry.inc_ws_dropped_messages("/ws/group", 3)
        registry.inc_ws_dropped_messages("/ws/group", 0)
        registry.inc_ws_dropped_messages("/ws/other")
        text = registry.exposition()[0].decode()
        assert f'{WS_CONNECTIONS_ACTIVE}{{endpoint="/ws/group"}} 1.0' in text
        assert f'{WS_CONNECTIONS_ACTIVE}{{endpoint="{ROUTE_OVERFLOW_LABEL}"}} 1.0' in text
        assert f'{WS_DROPPED_MESSAGES_TOTAL}{{endpoint="/ws/group"}} 3.0' in text
        assert f'{WS_DROPPED_MESSAGES_TOTAL}{{endpoint="{ROUTE_OVERFLOW_LABEL}"}} 1.0' in text

    def test_export_and_pool_gauges_clamp_negative_readings(self) -> None:
        """Export and pool gauges publish the readings and never go below zero."""
        registry = MetricsRegistry()
        registry.set_export_utilisation(queue_depth=4, workers_active=-1, workers_capacity=3)
        registry.set_db_pool_state(checked_out=2, overflow=-5)
        registry.observe_db_pool_wait(-0.5)
        registry.observe_db_pool_wait(0.02)
        text = registry.exposition()[0].decode()
        assert f"{EXPORT_QUEUE_DEPTH} 4.0" in text
        assert f"{EXPORT_WORKERS_ACTIVE} 0.0" in text
        assert f"{EXPORT_WORKERS_CAPACITY} 3.0" in text
        assert f"{DB_POOL_CHECKED_OUT} 2.0" in text
        assert f"{DB_POOL_OVERFLOW} 0.0" in text
        assert f"{DB_POOL_WAIT_SECONDS}_count 2.0" in text
        assert f"{DB_POOL_WAIT_SECONDS}_sum 0.02" in text
