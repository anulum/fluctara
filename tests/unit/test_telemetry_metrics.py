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
    HAS_PROMETHEUS,
    OPERATIONAL_ALERTS_OPENED_TOTAL,
    OPERATIONAL_SIGNALS_TOTAL,
    REQUEST_DURATION,
    REQUESTS_IN_FLIGHT,
    REQUESTS_TOTAL,
    MetricsRegistry,
)


class TestDisabled:
    def test_no_op_without_sdk(self, monkeypatch: pytest.MonkeyPatch) -> None:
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


@pytest.mark.skipif(not HAS_PROMETHEUS, reason="prometheus-client not installed")
class TestEnabled:
    def test_enabled_flag(self) -> None:
        assert MetricsRegistry().enabled is True

    def test_snapshot_reads_back_the_recorded_requests(self) -> None:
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
        registry = MetricsRegistry()
        registry.inc_in_flight()
        registry.inc_in_flight()
        registry.dec_in_flight()
        text = registry.exposition()[0].decode()
        assert f"{REQUESTS_IN_FLIGHT} 1.0" in text

    def test_operational_projection_has_only_bounded_labels(self) -> None:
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
        registry = MetricsRegistry()
        payload, content_type = registry.exposition()
        assert isinstance(payload, bytes)
        assert "text/plain" in content_type
