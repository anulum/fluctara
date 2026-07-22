# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Metrics Middleware
"""Tests for the HTTP metrics middleware.

Wraps a minimal Starlette app so the middleware is exercised in isolation:
a matched route records its template and status, an unmatched path records the
``<unmatched>`` placeholder, an endpoint that raises is still recorded as a
``500``, and the in-flight gauge returns to zero. Skipped when
``prometheus-client`` is absent (the registry would be a no-op with nothing to
assert on).
"""

from __future__ import annotations

from typing import Any

import pytest
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from fluctara.telemetry.http_middleware import MetricsMiddleware
from fluctara.telemetry.metrics import HAS_PROMETHEUS, REQUESTS_IN_FLIGHT, MetricsRegistry

pytestmark = pytest.mark.skipif(not HAS_PROMETHEUS, reason="prometheus-client not installed")


async def _ok(request: Any) -> Any:
    return PlainTextResponse("ok")


async def _boom(request: Any) -> Any:
    raise RuntimeError("boom")


async def _item(request: Any) -> Any:
    return PlainTextResponse(request.path_params["item_id"])


def _app(registry: MetricsRegistry, *, raise_server_exceptions: bool = True) -> TestClient:
    app = Starlette(
        routes=[Route("/ok", _ok), Route("/boom", _boom), Route("/item/{item_id}", _item)]
    )
    app.add_middleware(MetricsMiddleware, registry=registry)
    return TestClient(app, raise_server_exceptions=raise_server_exceptions)


def test_records_route_template_and_status() -> None:
    registry = MetricsRegistry()
    resp = _app(registry).get("/ok")
    assert resp.status_code == 200
    text = registry.exposition()[0].decode()
    assert 'route="/ok"' in text
    assert 'status="200"' in text


def test_path_param_collapses_to_template() -> None:
    registry = MetricsRegistry()
    resp = _app(registry).get("/item/abc123")
    assert resp.status_code == 200
    text = registry.exposition()[0].decode()
    assert 'route="/item/{item_id}"' in text


def test_unmatched_path_uses_placeholder() -> None:
    registry = MetricsRegistry()
    resp = _app(registry).get("/does-not-exist")
    assert resp.status_code == 404
    text = registry.exposition()[0].decode()
    assert 'route="<unmatched>"' in text


def test_exception_recorded_as_500() -> None:
    registry = MetricsRegistry()
    resp = _app(registry, raise_server_exceptions=False).get("/boom")
    assert resp.status_code == 500
    text = registry.exposition()[0].decode()
    assert 'status="500"' in text


def test_in_flight_returns_to_zero() -> None:
    registry = MetricsRegistry()
    _app(registry).get("/ok")
    text = registry.exposition()[0].decode()
    assert f"{REQUESTS_IN_FLIGHT} 0.0" in text
