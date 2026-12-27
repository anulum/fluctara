# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Service health answer
"""One answer to "is this service serving", shared by every health route.

The answer is measured, not declared: the API line is ok because the request reached this
function, and the database line is the result of a ``SELECT 1`` against the configured
engine. ``uptime_seconds`` counts from the moment this module was first imported, which is
process start for every deployment that imports the app at boot.

``release`` is the commit this process was started from. ``deploy/setup.sh`` and
``deploy/update.sh`` install the project in editable mode from the application tree and
write the full commit ID to ``DEPLOYED_SHA`` at its root just before they start the
service, so the record is read once, at import, from the tree root three levels above
this package (or from the path in ``FLUCTARA_RELEASE_RECORD``). An installation without a
well-formed record, such as a wheel, a container or an undeployed checkout, reports
``unrecorded`` rather than a guess.
"""

from __future__ import annotations

import math
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from fluctara import __version__

if TYPE_CHECKING:
    from collections.abc import Callable

    from fluctara.ws.backplane import WsBackplane

#: Import time of this module, used as the process's start time.
_STARTED_AT: datetime = datetime.now(UTC)

#: What ``release`` reports when no well-formed release record exists.
UNRECORDED_RELEASE = "unrecorded"

_COMMIT_ID = re.compile(r"[0-9a-f]{40}")


def _read_release_record() -> str:
    """Return the full commit ID in the release record, or :data:`UNRECORDED_RELEASE`."""
    configured = os.environ.get("FLUCTARA_RELEASE_RECORD")
    record = (
        Path(configured) if configured else Path(__file__).resolve().parents[3] / "DEPLOYED_SHA"
    )
    try:
        text = record.read_text(encoding="ascii").strip()
    except OSError, UnicodeDecodeError:
        return UNRECORDED_RELEASE
    return text if _COMMIT_ID.fullmatch(text) else UNRECORDED_RELEASE


#: The commit this process was started from, read once at import.
_RELEASE: str = _read_release_record()


def uptime_seconds() -> float:
    """Return the seconds elapsed since this module was imported."""
    return round((datetime.now(UTC) - _STARTED_AT).total_seconds(), 2)


#: Connect timeout (seconds) for the dedicated non-pooled database health probe.
HEALTH_DB_PROBE_TIMEOUT_S: float = 1.0


def _probe_connect_args(url: Any, timeout_s: float) -> dict[str, Any]:
    """Build backend-specific short-timeout connect arguments for a health probe."""
    backend = url.get_backend_name()
    if backend == "sqlite":
        return {"check_same_thread": False, "timeout": timeout_s}
    if backend == "postgresql":
        return {"connect_timeout": max(1, int(math.ceil(timeout_s)))}
    return {}


def database_state() -> str:
    """Return ``ok`` when a trivial query reaches the database, ``unavailable`` otherwise.

    When the configured SQLAlchemy engine uses a bounded ``QueuePool``, the probe opens a
    dedicated single-use ``NullPool`` connection with a short connect timeout
    (:data:`HEALTH_DB_PROBE_TIMEOUT_S`) instead of competing for a slot in the shared
    application pool. Exhausted request pools therefore cannot stall health checks or
    deadlock the service.
    """
    try:
        import sqlalchemy
        from sqlalchemy.pool import NullPool, QueuePool

        from fluctara.db.engine import get_engine

        engine = get_engine()
        if isinstance(engine, sqlalchemy.Engine) and isinstance(engine.pool, QueuePool):
            probe = sqlalchemy.create_engine(
                engine.url,
                poolclass=NullPool,
                connect_args=_probe_connect_args(engine.url, HEALTH_DB_PROBE_TIMEOUT_S),
                echo=False,
            )
            try:
                with probe.connect() as conn:
                    conn.execute(sqlalchemy.text("SELECT 1"))
            finally:
                probe.dispose()
        else:
            with engine.connect() as conn:
                conn.execute(sqlalchemy.text("SELECT 1"))
    except Exception:
        return "unavailable"
    return "ok"


def service_health() -> dict[str, str]:
    """Return this service's health: the API line, database probe, version and release."""
    checks: dict[str, str] = {"api": "ok", "version": __version__, "release": _RELEASE}
    checks["database"] = database_state()
    checks["status"] = "ok" if checks["database"] == "ok" else "degraded"
    return checks


def service_health_report() -> dict[str, Any]:
    """Return :func:`service_health` with the observation time and the process uptime."""
    report: dict[str, Any] = dict(service_health())
    report["timestamp"] = datetime.now(UTC).isoformat()
    report["uptime_seconds"] = uptime_seconds()
    return report


def probe_router(*, redis_configured: bool) -> APIRouter:
    """Register process liveness, dependency readiness and the legacy health route."""
    router = APIRouter()

    @router.get("/live", response_class=JSONResponse)
    async def live() -> JSONResponse:
        """Report a responsive process without contacting dependencies."""
        return JSONResponse({"status": "ok"}, headers={"Cache-Control": "no-store"})

    @router.get(
        "/ready",
        response_class=JSONResponse,
        responses={503: {"description": "A required service dependency is unavailable"}},
    )
    async def ready(request: Request) -> JSONResponse:
        """Probe the database, configured Redis and the owned lifespan workers."""
        checks = await run_in_threadpool(service_health)
        state = request.app.state
        if redis_configured:
            backplane: WsBackplane | None = getattr(state, "ws_backplane", None)
            checks["redis"] = (
                "ok" if backplane is not None and await backplane.ready() else "unavailable"
            )
        else:
            checks["redis"] = "disabled"
        workers: list[Callable[[], bool] | None] = [
            getattr(request.state, name, None)
            for name in ("security_notice_ready", "commerce_recovery_ready")
        ]
        working = all(worker_ready is not None and worker_ready() for worker_ready in workers)
        checks["workers"] = "ok" if working else "unavailable"
        unavailable = "unavailable" in checks.values()
        if unavailable:
            checks["status"] = "degraded"
        warmup = getattr(request.state, "warm_after_ready", None)
        return JSONResponse(
            checks,
            status_code=503 if unavailable else 200,
            background=BackgroundTask(warmup) if not unavailable and warmup else None,
            headers={"Cache-Control": "no-store"},
        )

    @router.get("/health")
    def health() -> dict[str, str]:
        """Keep the legacy health report available to existing callers."""
        return service_health()

    return router
