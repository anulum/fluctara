<!--
SPDX-License-Identifier: AGPL-3.0-or-later
Commercial license available
© Concepts 1996–2026 Miroslav Šotek. All rights reserved.
© Code 2020–2026 Miroslav Šotek. All rights reserved.
ORCID: 0009-0009-3560-0851
Contact: www.anulum.li | protoscience@anulum.li
Fluctara — Service Health Metrics and Service-Level Objectives
-->

# Service Health Metrics and SLOs

When `FLUCTARA_METRICS_ENABLED=1` is set and the optional `prometheus-client` dependency is installed, Fluctara exposes a Prometheus exposition payload on `GET /metrics` backed by a private `MetricsRegistry` (`src/fluctara/telemetry/metrics.py`), a pure-ASGI `MetricsMiddleware` (`src/fluctara/telemetry/http_middleware.py`), and runtime health collectors (`src/fluctara/telemetry/collectors.py`).

## Metric Inventory

| Metric | Type | Labels | Meaning |
|---|---|---|---|
| `fluctara_http_requests_total` | Counter | `method`, `route`, `status` | Total HTTP requests completed per route template and status code. |
| `fluctara_http_request_duration_seconds` | Histogram | `method`, `route` | Wall-clock HTTP request duration in seconds. |
| `fluctara_http_requests_in_flight` | Gauge | — | HTTP requests currently being served. |
| `fluctara_ws_connections_active` | Gauge | `endpoint` | Accepted WebSocket connections that are still open, by matched endpoint template. A refused handshake or an unmatched path adds no series. |
| `fluctara_ws_dropped_messages_total` | Counter | `endpoint` | Outbound frames discarded by a connection's full send queue (drop-oldest), counted by the `/ws/group` mailbox as each one happens. |
| `fluctara_export_queue_depth` | Gauge | — | Durable Studio export jobs waiting in `reserved` state for dispatch. |
| `fluctara_export_workers_active` | Gauge | — | Studio export jobs currently executing (`started`). |
| `fluctara_export_workers_capacity` | Gauge | — | Concurrent export slots of the bound Studio export worker (`FLUCTARA_STUDIO_EXPORT_WORKERS`); `0` while no worker is bound. |
| `fluctara_db_pool_checked_out` | Gauge | — | Active checked-out SQLAlchemy `QueuePool` connections. |
| `fluctara_db_pool_overflow` | Gauge | — | Open SQLAlchemy `QueuePool` overflow connections (`>= 0`). |
| `fluctara_db_pool_wait_seconds` | Histogram | — | Time spent waiting to acquire a connection from the ORM `QueuePool`. |
| `fluctara_operational_signals_total` | Counter | `domain`, `signal`, `outcome` | Privacy-minimised operational signals projected from the durable control plane. |
| `fluctara_operational_alerts_opened_total` | Counter | `domain`, `severity` | Durable local operational alerts opened. |

## Cardinality Bounding

Unmatched HTTP paths collapse to `<unmatched>`, path parameters collapse to `{name}` route templates, request methods outside `GET`, `HEAD`, `POST`, `PUT`, `PATCH`, `DELETE`, `OPTIONS`, `TRACE` and `CONNECT` are recorded as `OTHER`, and both HTTP routes and WebSocket endpoints enforce a hard cardinality ceiling (`MAX_TRACKED_ROUTES = 512`). Once 512 distinct labels have been registered, any additional distinct label folds into `<overflow>`, guaranteeing that `/metrics` memory and scrape payload size stay strictly bounded regardless of caller traffic.

`MetricsRegistry` also validates inputs before recording or returning a no-op: `max_routes`, HTTP `status` (`100` to `599`), WebSocket drop `count`, Studio export utilisation counts, and database pool counts reject booleans and non-integers; `alert_opened` requires a boolean; and request and pool-wait durations reject booleans and non-finite (`NaN`/`inf`) values while clamping negative clock drift to `0.0` so cumulative histogram sums cannot be corrupted.

## Distributed Tracing

When `FLUCTARA_OTEL_EXPORTER_OTLP_ENDPOINT` is set to a non-blank `http://` or `https://` collector URL and the optional OpenTelemetry SDK is installed, `init_tracing` (`src/fluctara/telemetry/tracing.py`) installs a `TracerProvider` with an OTLP/HTTP `BatchSpanProcessor` and wires `TracingMiddleware` around incoming requests using `get_tracer()`. Blank or `None` endpoints skip initialisation and return `False`; non-HTTP(S) endpoint values and blank `service_name` arguments raise `ValueError`.

`TracingMiddleware` opens a span per request and renames and tags it in a `finally` block once routing resolves (`http.request.method`, `http.route`, and `http.response.status_code`). Parameterised routes collapse to their Starlette route templates, and unhandled downstream exceptions still record the matched route template alongside HTTP status `500`.

## Measured Service-Level Objectives

The objectives below are derived directly from the single-process production-like load baseline measured on ML350 (`god-of-the-math`, 4 pinned server CPUs, SQLite WAL, 1,024 provisioned accounts; see `tools/load_baseline.py`). Any higher concurrency tier requires a fresh measured baseline after scaling changes land.

| Surface | Operating Envelope (Single Uvicorn Worker) | Latency Objective | Availability / Error Objective | Saturation Guard |
|---|---|---|---|---|
| Authenticated HTTP route mix | `<= 4` concurrent users (`~85–100 req/s`) | `p99 <= 120 ms`, `p50 <= 50 ms` | `< 0.5 %` non-`429` error rate | `fluctara_db_pool_wait_seconds` p99 `< 100 ms`; `checked_out < pool_size + max_overflow` |
| Authenticated HTTP burst | `<= 32` concurrent users (`~80 req/s`) | `p99 <= 1,000 ms`, `p50 <= 400 ms` | `< 0.5 %` non-`429` error rate | `GET /health` remains `200` within `< 1.0 s` |
| WebSocket group fan-out | `<= 64` active rooms (`512` sockets, `~1,850 deliveries/s`) | `p99 <= 200 ms`, `p50 <= 15 ms` | `0 %` undelivered frames on healthy clients | `fluctara_ws_dropped_messages_total` increases only on stalled peers; OS `RLIMIT_NOFILE` sized above peak sockets |
| Group session lifecycle | `<= 8` concurrent room lifecycles (`~17 cycles/s`) | `p99 <= 900 ms`, `p50 <= 450 ms` | `< 0.5 %` cycle error rate | Single-process CPU below sustained `95 %` |
| Studio export worker | Local worker with `FLUCTARA_STUDIO_EXPORT_WORKERS` slots (default 1), reported by `fluctara_export_workers_capacity` | Bounded by `StudioExportRuntime.job_seconds` | `0 %` lost reservations across restart | Alert when `fluctara_export_queue_depth > 0` for `> 10 min` with `workers_active == 0` |

## Telemetry Module Reference

| Module | Public Symbols | Role |
|---|---|---|
| `fluctara.telemetry.metrics` | `MetricsRegistry`, metric name constants, `MAX_TRACKED_ROUTES`, `ROUTE_OVERFLOW_LABEL`, `HTTP_METHODS`, `METHOD_OTHER_LABEL` | Private Prometheus registry with strict numeric/boolean validation, bounded route/method labels, snapshot aggregation, and text exposition. |
| `fluctara.telemetry.tracing` | `DEFAULT_SERVICE_NAME`, `init_tracing`, `get_tracer`, `TracingMiddleware` | Optional OTLP/HTTP tracer provider initialisation and per-request span middleware with route-template naming and HTTP `500` error attribution. |
