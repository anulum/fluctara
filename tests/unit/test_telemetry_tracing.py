# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test OpenTelemetry Tracing
"""Tests for OpenTelemetry tracing initialisation and the request middleware.

Covers the skip paths (SDK absent, ``None``/empty/whitespace endpoint), real
OTLP/HTTP wire export to a local loopback HTTP collector with global provider
restoration, strict endpoint/service-name validation, and middleware span
behaviour against a local in-memory span exporter for both successful requests
and unhandled route exceptions.
"""

from __future__ import annotations

import importlib.util
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import ModuleType
from typing import Any, cast

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.util._once import Once
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from fluctara.telemetry import tracing as tracing_module
from fluctara.telemetry.tracing import TracingMiddleware, get_tracer, init_tracing

_MISSING = object()


def _copy_without_modules(module: ModuleType, *blocked: str) -> Any:
    """Execute ``module`` in an isolated namespace with ``blocked`` imports hidden."""
    path = module.__file__
    assert path is not None
    name = f"{module.__name__}__isolated_copy"
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    copy = importlib.util.module_from_spec(spec)
    modules_map: dict[str, Any] = cast(Any, sys.modules)
    saved = {key: modules_map.get(key, _MISSING) for key in (*blocked, name)}
    try:
        for key in blocked:
            modules_map[key] = None
        modules_map[name] = copy
        spec.loader.exec_module(copy)
    finally:
        for key, prior in saved.items():
            if prior is _MISSING:
                modules_map.pop(key, None)
            else:
                modules_map[key] = prior
    return copy


class TestInitSkip:
    """Verify tracing skips initialisation when the SDK or endpoint is absent."""

    def test_no_sdk(self) -> None:
        """Missing OpenTelemetry packages or OTLP exporter set ``HAS_OTEL`` false cleanly."""
        absent = _copy_without_modules(tracing_module, "opentelemetry")
        assert absent.HAS_OTEL is False
        assert absent.init_tracing("http://collector:4318") is False

        no_exporter = _copy_without_modules(
            tracing_module,
            "opentelemetry.exporter.otlp.proto.http.trace_exporter",
        )
        assert no_exporter.HAS_OTEL is False
        assert no_exporter.init_tracing("http://collector:4318") is False

    def test_no_endpoint(self) -> None:
        """A ``None`` endpoint skips tracer provider setup."""
        assert init_tracing(None) is False

    def test_empty_endpoint(self) -> None:
        """An empty or whitespace-only endpoint skips setup without installing a provider."""
        assert init_tracing("") is False
        assert init_tracing("   ") is False


class TestInitialise:
    """Verify tracer provider and OTLP/HTTP exporter wiring against a loopback collector."""

    def test_installs_provider_and_exporter(self) -> None:
        """Initialisation installs a real provider exporting OTLP spans over HTTP."""
        received: list[tuple[str, bytes]] = []

        class _OtlpCaptureHandler(BaseHTTPRequestHandler):
            """Capture incoming OTLP HTTP span batches without writing stderr logs."""

            def do_POST(self) -> None:
                """Store the request path and raw protobuf payload and answer HTTP 200."""
                length = int(self.headers["Content-Length"])
                received.append((self.path, self.rfile.read(length)))
                self.send_response(200)
                self.end_headers()

            def log_message(self, format: str, *args: object) -> None:
                """Silence default HTTPServer access logging during tests."""
                return None

        collector = HTTPServer(("127.0.0.1", 0), _OtlpCaptureHandler)
        port = collector.server_address[1]
        thread = threading.Thread(target=collector.serve_forever, daemon=True)
        thread.start()

        trace_obj: Any = trace
        prev_provider = trace_obj._TRACER_PROVIDER
        prev_once = trace_obj._TRACER_PROVIDER_SET_ONCE
        trace_obj._TRACER_PROVIDER = None
        trace_obj._TRACER_PROVIDER_SET_ONCE = Once()
        try:
            assert (
                init_tracing(f"  http://127.0.0.1:{port}/v1/traces  ", service_name="  svc  ")
                is True
            )
            with get_tracer().start_as_current_span("otlp-wire-check"):
                pass
            active = trace.get_tracer_provider()
            assert isinstance(active, TracerProvider)
            try:
                assert active.force_flush(timeout_millis=5_000) is True
            finally:
                active.shutdown()
            assert any(
                path == "/v1/traces" and b"svc" in body and b"otlp-wire-check" in body
                for path, body in received
            )
        finally:
            trace_obj._TRACER_PROVIDER = prev_provider
            trace_obj._TRACER_PROVIDER_SET_ONCE = prev_once
            collector.shutdown()
            collector.server_close()


async def _ok(request: Any) -> Any:
    """Return a plain 200 response for tracing middleware tests."""
    return PlainTextResponse("ok")


async def _item(request: Any) -> Any:
    """Echo the captured ``item_id`` path parameter."""
    return PlainTextResponse(request.path_params["item_id"])


async def _boom(request: Any) -> Any:
    """Raise an unhandled error to verify failure span attributes."""
    raise RuntimeError("boom")


class TestMiddleware:
    """Verify request spans emitted by ``TracingMiddleware`` against a local exporter."""

    def _client_and_exporter(
        self, *, raise_server_exceptions: bool = True
    ) -> tuple[TestClient, InMemorySpanExporter]:
        """Build a Starlette client with a local in-memory OpenTelemetry span exporter."""
        provider = TracerProvider()
        exporter = InMemorySpanExporter()
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        tracer = provider.get_tracer("test")
        app = Starlette(
            routes=[
                Route("/ok", _ok),
                Route("/item/{item_id}", _item),
                Route("/boom/{item_id}", _boom),
            ]
        )
        app.add_middleware(TracingMiddleware, tracer=tracer)
        return TestClient(app, raise_server_exceptions=raise_server_exceptions), exporter

    def test_span_per_request_with_attributes(self) -> None:
        """Each handled HTTP request finishes a span tagged with method, route and status."""
        client, exporter = self._client_and_exporter()
        assert client.get("/ok").status_code == 200
        spans = exporter.get_finished_spans()
        span = next(s for s in spans if s.name == "GET /ok")
        assert span.attributes is not None
        assert span.attributes["http.request.method"] == "GET"
        assert span.attributes["http.route"] == "/ok"
        assert span.attributes["http.response.status_code"] == 200

    def test_route_template_in_span_name(self) -> None:
        """Parameterised routes record the route template rather than raw path segments."""
        client, exporter = self._client_and_exporter()
        client.get("/item/abc123")
        spans = exporter.get_finished_spans()
        assert any(s.name == "GET /item/{item_id}" for s in spans)

    def test_the_start_of_the_server_opens_no_span(self) -> None:
        """Only HTTP requests are traced; start-up and shutdown pass untouched."""
        client, exporter = self._client_and_exporter()
        with client:
            assert client.get("/ok").status_code == 200
        assert [span.name for span in exporter.get_finished_spans()] == ["GET /ok"]

    def test_get_tracer_returns_a_tracer(self) -> None:
        """``get_tracer()`` returns a tracer exposing ``start_as_current_span``."""
        tracer = get_tracer()
        assert tracer is not None
        assert hasattr(tracer, "start_as_current_span")

    def test_validation_and_unhandled_exception_span_attributes(self) -> None:
        """Reject invalid tracing config and tag failing spans with route template and 500."""
        for bad_service in ("", "   ", cast(Any, 123)):
            with pytest.raises(ValueError, match="service_name"):
                init_tracing("http://collector:4318", service_name=bad_service)

        with pytest.raises(ValueError, match="endpoint"):
            init_tracing(cast(Any, 123))
        with pytest.raises(ValueError, match="http://"):
            init_tracing("ftp://collector:4318")

        client, exporter = self._client_and_exporter(raise_server_exceptions=False)
        resp = client.get("/boom/abc123")
        assert resp.status_code == 500
        spans = exporter.get_finished_spans()
        span = next(s for s in spans if s.name == "GET /boom/{item_id}")
        assert span.attributes is not None
        assert span.attributes["http.request.method"] == "GET"
        assert span.attributes["http.route"] == "/boom/{item_id}"
        assert span.attributes["http.response.status_code"] == 500
