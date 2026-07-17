# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Monitoring Standalone Compatibility (Batch E Phase 2)
"""Standalone-compatible /api/v2/monitoring/* routes.

Mirrors the contract surface of CCW Standalone
`production_security.py monitoring_router` — health, metrics, and
request log endpoints used by ops/dashboards.

**Authorisation (lead first):**
- ``/metrics`` and ``/logs`` are operator telemetry — they expose
  deployment-wide counters and request logs, not per-user state — so
  they require the operator role (``require_operator``), matching the
  standalone's ``require_roles(UserRole.ADMIN)`` gate. An authenticated
  non-operator caller is refused with ``403``.
- ``/health`` is an unauthenticated-shaped liveness probe kept open to
  any authenticated caller (it exposes only status/uptime/version).

**Caveats (lead first):**
- Closed-form stubs only — there is NO real metric collection, NO
  real request log capture. Health and metrics return deterministic
  in-memory counters.
- Tests verify SHAPE only (key set, types, status codes, pagination)
  plus the operator-role gate.
"""

from __future__ import annotations

from datetime import UTC, datetime
from threading import RLock
from typing import Any

from fastapi import APIRouter, Depends, Query

from fluctara.api.v1.deps import require_operator

router = APIRouter(prefix="/api/v2/monitoring", tags=["monitoring"])


_LOCK = RLock()
_STARTED_AT: datetime = datetime.now(UTC)
_request_logs: list[dict[str, Any]] = []
_counters: dict[str, int] = {
    "request_count": 0,
    "error_count": 0,
    "rate_limit_hits": 0,
}


def _uptime_seconds() -> float:
    return round((datetime.now(UTC) - _STARTED_AT).total_seconds(), 2)


@router.get("/health")
def health_check() -> dict[str, Any]:
    return {
        "status": "healthy",
        "timestamp": datetime.now(UTC).isoformat(),
        "version": "1.0.0",
        "uptime_seconds": _uptime_seconds(),
    }


@router.get("/metrics")
def get_metrics(_operator: str = Depends(require_operator)) -> dict[str, Any]:
    with _LOCK:
        total_requests = _counters["request_count"]
        total_errors = _counters["error_count"]
    return {
        "status": "healthy",
        "timestamp": datetime.now(UTC).isoformat(),
        "uptime_seconds": _uptime_seconds(),
        "total_requests": total_requests,
        "total_errors": total_errors,
        "requests_per_minute": 0.0,
        "error_rate_percent": 0.0,
        "avg_response_time_ms": 0.0,
        "rate_limit_hits": _counters["rate_limit_hits"],
        "active_users": 0,
        "active_api_keys": 0,
    }


@router.get("/logs")
def get_request_logs(
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    status_code: int | None = Query(None),
    _operator: str = Depends(require_operator),
) -> dict[str, Any]:
    with _LOCK:
        logs = list(_request_logs)
    if status_code is not None:
        logs = [log for log in logs if log.get("status_code") == status_code]
    total = len(logs)
    page = logs[offset : offset + limit]
    return {"total": total, "offset": offset, "limit": limit, "logs": page}
