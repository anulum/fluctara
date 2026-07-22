# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Metrics Endpoint
"""Integration tests for the /metrics endpoint wired into the app factory.

Builds the real application with metrics enabled and asserts that ``/metrics``
is served unauthenticated (auth-exempt like ``/health``), exposes the Prometheus
payload, and reflects a prior request's route template — and that the endpoint
is absent (404) when metrics are disabled, the default.
"""

from __future__ import annotations

import pytest
from starlette.testclient import TestClient

from fluctara.server import create_app
from fluctara.telemetry.metrics import HAS_PROMETHEUS, REQUESTS_TOTAL


@pytest.mark.skipif(not HAS_PROMETHEUS, reason="prometheus-client not installed")
def test_metrics_exposed_and_records_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLUCTARA_METRICS_ENABLED", "1")
    client = TestClient(create_app())

    assert client.get("/health").status_code == 200

    # Unauthenticated scrape must be allowed (auth-exempt) and expose the payload.
    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert REQUESTS_TOTAL in resp.text
    assert 'route="/health"' in resp.text


def test_metrics_absent_when_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FLUCTARA_METRICS_ENABLED", raising=False)
    client = TestClient(create_app())
    assert client.get("/metrics").status_code == 404
