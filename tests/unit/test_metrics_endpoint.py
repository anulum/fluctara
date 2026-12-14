# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Metrics Endpoint
"""Integration tests for the /metrics endpoint wired into the app factory.

Builds the real application with metrics enabled and asserts that loopback
collectors can request ``/metrics`` without credentials. The response exposes the Prometheus
payload, and reflects a prior request's route template — and that the endpoint
is absent (404) when metrics are disabled, the default.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager

from starlette.testclient import TestClient

from fluctara.server import create_app
from fluctara.telemetry.metrics import REQUESTS_TOTAL


@contextmanager
def _metrics_env(value: str | None) -> Iterator[None]:
    """Temporarily set or clear ``FLUCTARA_METRICS_ENABLED`` and restore prior state."""
    previous = os.environ.pop("FLUCTARA_METRICS_ENABLED", None)
    try:
        if value is not None:
            os.environ["FLUCTARA_METRICS_ENABLED"] = value
        yield
    finally:
        os.environ.pop("FLUCTARA_METRICS_ENABLED", None)
        if previous is not None:
            os.environ["FLUCTARA_METRICS_ENABLED"] = previous


def test_metrics_exposed_and_records_requests() -> None:
    """Loopback clients scrape Prometheus metrics while remote hosts receive 404."""
    with _metrics_env("0"), _metrics_env("1"):
        app = create_app()
        client = TestClient(app, client=("127.0.0.1", 50000))

        assert client.get("/health").status_code == 200

        resp = client.get("/metrics")
        assert resp.status_code == 200
        assert resp.headers["Cache-Control"] == "no-store"
        assert REQUESTS_TOTAL in resp.text
        assert 'route="/health"' in resp.text

        ipv6 = TestClient(app, client=("::1", 50000))
        assert ipv6.get("/metrics").status_code == 200

        remote = TestClient(app, client=("192.0.2.20", 50000))
        refused = remote.get("/metrics")
        assert refused.status_code == 404
        assert refused.headers["Cache-Control"] == "no-store"
        assert refused.content == b""


def test_metrics_absent_when_disabled() -> None:
    """The ``/metrics`` route returns 404 when metrics collection is disabled."""
    with _metrics_env(None):
        client = TestClient(create_app())
        assert client.get("/metrics").status_code == 404
