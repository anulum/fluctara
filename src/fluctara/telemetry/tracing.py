# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — OpenTelemetry Tracing
"""OpenTelemetry distributed tracing, initialised only when an OTLP endpoint is set.

Wires a tracer provider that exports spans over OTLP/HTTP and a middleware that
wraps each request in a span named by its route template. It is a no-op unless
both the SDK is installed and ``FLUCTARA_OTEL_EXPORTER_OTLP_ENDPOINT`` is
configured, so the default install neither imports the SDK nor emits spans. The
stable ``opentelemetry-sdk``/``-api``/``-exporter`` packages are used with a
hand-written middleware rather than the beta auto-instrumentation package.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

from fluctara.telemetry.http_middleware import _route_label

if TYPE_CHECKING:
    from opentelemetry import trace
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor
else:
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError:
        trace = None
        OTLPSpanExporter = None
        Resource = None
        TracerProvider = None
        BatchSpanProcessor = None

HAS_OTEL = trace is not None

#: Default logical service name attached to exported spans.
DEFAULT_SERVICE_NAME = "fluctara"


def init_tracing(endpoint: str | None, *, service_name: str = DEFAULT_SERVICE_NAME) -> bool:
    """Initialise OTLP/HTTP tracing when the SDK is present and an endpoint is set.

    Parameters
    ----------
    endpoint : str | None
        The OTLP/HTTP collector endpoint. A falsy value skips initialisation.
    service_name : str
        The ``service.name`` resource attribute attached to spans.

    Returns
    -------
    bool
        ``True`` when a tracer provider was installed, ``False`` when skipped
        (the SDK is absent or no endpoint was given).

    Raises
    ------
    ValueError
        The service name or exporter settings are invalid.
    """
    if not isinstance(service_name, str) or not service_name.strip():
        raise ValueError("service_name must be a non-empty string")
    if not HAS_OTEL or endpoint is None:
        return False
    if not isinstance(endpoint, str):
        raise ValueError("endpoint must be a string or None")
    cleaned_endpoint = endpoint.strip()
    if not cleaned_endpoint:
        return False
    if not cleaned_endpoint.startswith(("http://", "https://")):
        raise ValueError("endpoint must use http:// or https://")
    resource = Resource.create({"service.name": service_name.strip()})
    provider = TracerProvider(resource=resource)
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=cleaned_endpoint)))
    trace.set_tracer_provider(provider)
    return True


def get_tracer() -> Any:
    """Return a tracer from the active provider for the request middleware."""
    return trace.get_tracer(DEFAULT_SERVICE_NAME)


class TracingMiddleware(BaseHTTPMiddleware):
    """Wrap each request in a span named by its route template."""

    def __init__(self, app: Any, *, tracer: Any) -> None:
        """Bind the ASGI application and the OpenTelemetry tracer.

        Parameters
        ----------
        app : Any
            Application that owns the render stores and workers.
        tracer : Any
            The OpenTelemetry tracer to open spans on.
        """
        super().__init__(app)
        self._tracer = tracer

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        """Open a span for the request and tag it with method, route and status.

        The span is created before routing (so it wraps the whole request), then
        renamed to include the route template once routing has resolved it — the
        matched route is not on the scope until ``call_next`` has run. Unhandled
        exceptions still receive the matched route template and status ``500``.
        """
        with self._tracer.start_as_current_span(request.method) as span:
            status_code = 500
            try:
                response = await call_next(request)
                status_code = response.status_code
                return response
            finally:
                route = _route_label(request)
                span.update_name(f"{request.method} {route}")
                span.set_attribute("http.request.method", request.method)
                span.set_attribute("http.route", route)
                span.set_attribute("http.response.status_code", status_code)
