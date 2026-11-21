# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Space-weather alert routes
"""Space-weather conditions for supplied values, and the Kp–RMSSD correlation of readings.

Previously lived alongside CGP in `cgp.py`; split out so each file owns a single
responsibility. The alert engine is imported inside each endpoint so importing this module
does not pull in the statistics stack — covered by
`tests/unit/test_startup.py::test_spaceweatheralerts_defers_engine`.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice

sw_alerts_router = APIRouter(prefix="/api/v1/spaceweather/alerts", tags=["spaceweather"])


class HRVKpRequest(BaseModel):
    """Readings as ``[kp, rmssd_ms]`` pairs of finite values."""

    model_config = ConfigDict(allow_inf_nan=False)
    readings: list[Annotated[list[float], Field(min_length=2, max_length=2)]] = Field(
        ..., max_length=10_000
    )


@sw_alerts_router.get("/evaluate")
async def sw_evaluate(
    kp: Annotated[float, Query(ge=0.0, le=9.0, allow_inf_nan=False)] = 3.0,
    solar_wind: Annotated[float, Query(ge=0.0, le=5000.0, allow_inf_nan=False)] = 400.0,
) -> list[dict[str, Any]]:
    """Report the storm level and high-speed solar wind for the supplied values."""
    from fluctara.spaceweather.alerts import evaluate_alerts

    return [asdict(alert) for alert in evaluate_alerts(kp, solar_wind)]


@sw_alerts_router.post("/hrv-correlation")
async def sw_hrv_correlation(req: HRVKpRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Correlate the supplied Kp and RMSSD pairs; at least three pairs are needed.

    RMSSD is biometric, so the correlation needs the biometric choice; nothing is kept.
    """
    require_biometric_choice(user_id)
    from fluctara.spaceweather.alerts import correlate_hrv_kp

    result = correlate_hrv_kp([(kp, rmssd) for kp, rmssd in req.readings])
    return asdict(result) if result else {"error": "Insufficient data (need >= 3 readings)"}
