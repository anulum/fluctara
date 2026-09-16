# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Operator monitoring routes
"""Operator monitoring routes under ``/api/v2/monitoring``.

Every number here is read back from something that recorded it:

- ``/health`` is the service's own health answer — the API line, a ``SELECT 1`` against the
  database and the running version — shared with the public ``/health`` route.
- ``/metrics`` reads the Prometheus registry the HTTP middleware writes into. When metrics
  are not enabled for this process there is nothing to read and the route says so with 501
  rather than answering with zeros.
- ``/logs`` has no store to read: requests are written to the process access log, which this
  service does not keep in a queryable form. The route refuses with 501 and names where the
  records are.

**Authorisation:** ``/metrics`` and ``/logs`` are deployment-wide operator telemetry and
require the operator role; ``/health`` stays open to any authenticated caller.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from fluctara.api.v1.deps import require_operator
from fluctara.ops.service_health import service_health_report, uptime_seconds

router = APIRouter(prefix="/api/v2/monitoring", tags=["monitoring"])

#: What an operator has to turn on before request metrics exist in this process.
METRICS_REQUIREMENT = (
    "Request metrics are recorded only when FLUCTARA_METRICS_ENABLED=1 and prometheus-client "
    "is installed; this process has no metrics registry."
)

#: Where the request records actually are, since this service keeps no queryable log store.
LOGS_LOCATION = (
    "Requests are written to the process access log by the access-log middleware. This service "
    "keeps no queryable request store, so there is no log page to return."
)


@router.get("/health")
def health_check() -> dict[str, Any]:
    """Return the service health answer with the observation time and process uptime."""
    return service_health_report()


@router.get("/metrics")
def get_metrics(request: Request, _operator: str = Depends(require_operator)) -> dict[str, Any]:
    """Return the request totals recorded by the HTTP metrics middleware."""
    registry = getattr(request.app.state, "metrics", None)
    totals = registry.snapshot() if registry is not None else None
    if totals is None:
        raise HTTPException(
            status_code=501,
            detail={
                "detail": "request metrics are not recorded",
                "requirement": METRICS_REQUIREMENT,
            },
        )
    requests_total = int(totals["requests"])
    server_errors = int(totals["server_errors"])
    observations = totals["duration_count"]
    return {
        "source": "prometheus_registry",
        "uptime_seconds": uptime_seconds(),
        "total_requests": requests_total,
        "server_errors": server_errors,
        "server_error_rate_percent": (
            round(100.0 * server_errors / requests_total, 4) if requests_total else None
        ),
        "mean_response_time_ms": (
            round(1000.0 * totals["duration_sum"] / observations, 3) if observations else None
        ),
    }


@router.get("/logs")
def get_request_logs(_operator: str = Depends(require_operator)) -> dict[str, Any]:
    """Refuse the request log page; the records live in the process access log."""
    raise HTTPException(
        status_code=501,
        detail={"detail": "request logs are not queryable here", "records": LOGS_LOCATION},
    )
