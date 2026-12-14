<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Telemetry Metrics Validation and Request Tracing Spans
-->

# Fixed (2026-12-13 — Telemetry metrics validation and request tracing spans)

- Hardened `MetricsRegistry` in `src/fluctara/telemetry/metrics.py` to reject boolean and non-integer inputs for `max_routes`, HTTP `status` (`100`–`599`), WebSocket drop counts, Studio export utilisation gauges, and database pool counts; require boolean `alert_opened`; and reject boolean or non-finite (`NaN`/`inf`) durations while clamping negative request durations to `0.0` so histogram totals stay intact.
- Hardened `init_tracing` and `TracingMiddleware` in `src/fluctara/telemetry/tracing.py` to strip whitespace endpoints, treat whitespace-only endpoints as disabled, reject non-HTTP(S) endpoint schemes and blank `service_name` values, and tag spans with the matched route template and HTTP status `500` in a `finally` block when a downstream route raises an unhandled exception.
- Completed remaining telemetry docstrings across `fluctara.telemetry.metrics`, `fluctara.telemetry.tracing`, `tests/unit/test_metrics_endpoint.py`, and `tests/unit/test_metrics_middleware.py`; replaced mocked OTLP setup and skip/monkeypatch shortcuts with real loopback OTLP/HTTP export and pure-stdlib module isolation at 100% dual-environment statement/branch coverage; and updated `docs/manual/operations/service-level-objectives.md` and `docs/sphinx/operations/service-level-objectives.rst` in parity with Sphinx `automodule` references.
