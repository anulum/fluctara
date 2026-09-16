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
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fluctara import __version__

#: Import time of this module, used as the process's start time.
_STARTED_AT: datetime = datetime.now(UTC)


def uptime_seconds() -> float:
    """Return the seconds elapsed since this module was imported."""
    return round((datetime.now(UTC) - _STARTED_AT).total_seconds(), 2)


def database_state() -> str:
    """Return ``ok`` when a trivial query reaches the database, ``unavailable`` otherwise."""
    try:
        import sqlalchemy

        from fluctara.db.engine import get_engine

        with get_engine().connect() as conn:
            conn.execute(sqlalchemy.text("SELECT 1"))
    except Exception:
        return "unavailable"
    return "ok"


def service_health() -> dict[str, str]:
    """Return the health of this service: the API line, the database probe and the version."""
    checks: dict[str, str] = {"api": "ok", "version": __version__}
    checks["database"] = database_state()
    checks["status"] = "ok" if checks["database"] == "ok" else "degraded"
    return checks


def service_health_report() -> dict[str, Any]:
    """Return :func:`service_health` with the observation time and the process uptime."""
    report: dict[str, Any] = dict(service_health())
    report["timestamp"] = datetime.now(UTC).isoformat()
    report["uptime_seconds"] = uptime_seconds()
    return report
