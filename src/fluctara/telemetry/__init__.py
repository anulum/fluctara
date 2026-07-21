# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Telemetry
"""Operational telemetry for the Fluctara backend.

Houses the observability subsystems that instrument the running service. The
first is Prometheus HTTP metrics (:class:`MetricsRegistry` +
:class:`MetricsMiddleware`), each import-guarded and wired in only when enabled,
so the core install and its request path are unchanged when the optional
``observability`` extra is absent.
"""

from __future__ import annotations

from fluctara.telemetry.errors import init_error_tracking
from fluctara.telemetry.http_middleware import MetricsMiddleware
from fluctara.telemetry.metrics import MetricsRegistry
from fluctara.telemetry.tracing import TracingMiddleware, get_tracer, init_tracing

__all__ = [
    "MetricsMiddleware",
    "MetricsRegistry",
    "TracingMiddleware",
    "get_tracer",
    "init_error_tracking",
    "init_tracing",
]
