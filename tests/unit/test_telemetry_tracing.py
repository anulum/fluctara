# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test OpenTelemetry Tracing
"""Tests for OpenTelemetry tracing initialisation and the request middleware.

Covers the skip paths (SDK absent, no endpoint, empty endpoint — all no-ops
returning ``False``) with the SDK faked, the initialise path (a tracer provider
is installed and the OTLP exporter wired), and the middleware span behaviour
against a real in-memory span exporter on a *local* provider (so the global
tracer provider is never mutated): a span per request named by its route
template, carrying method, route and status attributes.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from fluctara.telemetry import tracing as tracing_module
from fluctara.telemetry.tracing import HAS_OTEL, TracingMiddleware, get_tracer, init_tracing
from tests.unit._module_copy import fresh_copy


def _install_fake_otel(monkeypatch: Any) -> Any:
    provider = MagicMock()
    monkeypatch.setattr(tracing_module, "HAS_OTEL", True)
    monkeypatch.setattr(tracing_module, "Resource", MagicMock(), raising=False)
    monkeypatch.setattr(
        tracing_module, "TracerProvider", MagicMock(return_value=provider), raising=False
    )
    monkeypatch.setattr(tracing_module, "BatchSpanProcessor", MagicMock(), raising=False)
    monkeypatch.setattr(tracing_module, "OTLPSpanExporter", MagicMock(), raising=False)
    fake_trace = MagicMock()
    monkeypatch.setattr(tracing_module, "trace", fake_trace, raising=False)
    return fake_trace, provider


class TestInitSkip:
    """Verify tracing skips initialisation when the SDK or endpoint is absent."""

    def test_no_sdk(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Missing OpenTelemetry packages or OTLP exporter set ``HAS_OTEL`` false cleanly."""
        absent = fresh_copy(tracing_module, monkeypatch, modules={"opentelemetry": None})
        assert absent.HAS_OTEL is False
        assert absent.init_tracing("http://collector:4318") is False

        no_exporter = fresh_copy(
            tracing_module,
            monkeypatch,
            modules={"opentelemetry.exporter.otlp.proto.http.trace_exporter": None},
        )
        assert no_exporter.HAS_OTEL is False
        assert no_exporter.init_tracing("http://collector:4318") is False

        monkeypatch.setattr(tracing_module, "HAS_OTEL", False)
        assert init_tracing("http://collector:4318") is False

    def test_no_endpoint(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """A ``None`` endpoint skips tracer provider setup."""
        _install_fake_otel(monkeypatch)
        assert init_tracing(None) is False

    def test_empty_endpoint(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """An empty endpoint skips setup without setting a global tracer provider."""
        fake_trace, _ = _install_fake_otel(monkeypatch)
        assert init_tracing("") is False
        fake_trace.set_tracer_provider.assert_not_called()


class TestInitialise:
    """Verify tracer provider and OTLP exporter wiring on initialisation."""

    def test_installs_provider_and_exporter(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Initialisation attaches a batch span processor and installs the provider."""
        fake_trace, provider = _install_fake_otel(monkeypatch)
        assert init_tracing("http://collector:4318", service_name="svc") is True
        provider.add_span_processor.assert_called_once()
        fake_trace.set_tracer_provider.assert_called_once_with(provider)


async def _ok(request: Any) -> Any:
    return PlainTextResponse("ok")


async def _item(request: Any) -> Any:
    return PlainTextResponse(request.path_params["item_id"])


@pytest.mark.skipif(not HAS_OTEL, reason="opentelemetry-sdk not installed")
class TestMiddleware:
    """Verify request spans emitted by ``TracingMiddleware`` against a local exporter."""

    def _client_and_exporter(self) -> Any:
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import SimpleSpanProcessor
        from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
            InMemorySpanExporter,
        )

        provider = TracerProvider()
        exporter = InMemorySpanExporter()
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        tracer = provider.get_tracer("test")
        app = Starlette(routes=[Route("/ok", _ok), Route("/item/{item_id}", _item)])
        app.add_middleware(TracingMiddleware, tracer=tracer)
        return TestClient(app), exporter

    def test_span_per_request_with_attributes(self) -> None:
        """Each handled HTTP request finishes a span tagged with method, route and status."""
        client, exporter = self._client_and_exporter()
        assert client.get("/ok").status_code == 200
        spans = exporter.get_finished_spans()
        span = next(s for s in spans if s.name == "GET /ok")
        assert span.attributes["http.request.method"] == "GET"
        assert span.attributes["http.route"] == "/ok"
        assert span.attributes["http.response.status_code"] == 200

    def test_route_template_in_span_name(self) -> None:
        """Parameterised routes record the route template rather than raw path segments."""
        client, exporter = self._client_and_exporter()
        client.get("/item/abc123")
        spans = exporter.get_finished_spans()
        assert any(s.name == "GET /item/{item_id}" for s in spans)

    def test_get_tracer_returns_a_tracer(self) -> None:
        """``get_tracer()`` returns a tracer exposing ``start_as_current_span``."""
        tracer = get_tracer()
        assert tracer is not None
        assert hasattr(tracer, "start_as_current_span")
