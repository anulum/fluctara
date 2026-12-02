# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Telemetry
"""Operational telemetry for the Fluctara backend.

Houses the observability subsystems that instrument the running service:
Prometheus RED, WebSocket, export-queue and database-pool metrics
(:class:`MetricsRegistry`, :class:`MetricsMiddleware`,
:func:`refresh_runtime_metrics`, :func:`instrument_db_engine`), error tracking
and OpenTelemetry tracing. Each is import-guarded and wired in only when
enabled so the core request path is unchanged when disabled.
"""

from __future__ import annotations

from fluctara.telemetry.collectors import (
    instrument_db_engine,
    refresh_db_pool_metrics,
    refresh_export_metrics,
    refresh_runtime_metrics,
)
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
    "instrument_db_engine",
    "refresh_db_pool_metrics",
    "refresh_export_metrics",
    "refresh_runtime_metrics",
]
