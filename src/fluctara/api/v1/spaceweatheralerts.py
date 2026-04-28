# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Space Weather Alerts
"""Space-weather alert evaluation + HRV-Kp correlation endpoints.

Previously lived alongside CGP in `cgp.py`; split out so each file
owns a single responsibility (SHARED_CONTEXT rule 10, per the
2026-04-18 module-size broadcast).

Engine import (`fluctara.spaceweather.alerts`) stays inside each
endpoint so merely importing this module does not pull in the
numpy/scipy stack — the lazy-load behaviour is covered by
`tests/unit/test_startup.py::test_spaceweatheralerts_defers_engine`.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

sw_alerts_router = APIRouter(prefix="/api/v1/spaceweather/alerts", tags=["spaceweather"])


class HRVKpRequest(BaseModel):
    readings: list[list[float]]


@sw_alerts_router.get("/evaluate")
async def sw_evaluate(kp: float = 3.0, solar_wind: float = 400.0) -> list[dict[str, Any]]:
    from fluctara.spaceweather.alerts import evaluate_alerts

    return [asdict(a) for a in evaluate_alerts(kp, solar_wind)]


@sw_alerts_router.post("/hrv-correlation")
async def sw_hrv_correlation(req: HRVKpRequest) -> Any:
    from fluctara.spaceweather.alerts import correlate_hrv_kp

    pairs = [(r[0], r[1]) for r in req.readings if len(r) >= 2]
    result = correlate_hrv_kp(pairs)
    return asdict(result) if result else {"error": "Insufficient data (need >= 3 readings)"}
