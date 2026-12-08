# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — HRV Extras
"""Standalone-compatible HRV scan and adjustment routes.

``/scan`` correlates the HRV readings a caller supplies with the Kp value paired with each,
reporting Pearson's r and its two-sided p-value. ``/adjust`` answers 501: no effect of
space weather on HRV or sessions is established, so no protocol adjustment is derived.
Earlier versions paired every reading with a Schumann frequency fixed at 7.83 Hz and a
cosmic-ray flux computed from Kp, filled missing SDNN and LF/HF with invented values, and
chose protocols from the result.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING, Any, cast

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice

if TYPE_CHECKING:
    from fluctara.spaceweather.hrv_correlation import HRVGeomagReport

router = APIRouter(prefix="/api/v1/hrv", tags=["hrv"])

NO_ADJUSTMENT = (
    "No effect of space weather on HRV or sessions is established, so no protocol "
    "adjustment is derived. POST /api/v1/hrv/scan reports the correlations of your readings."
)


class HRVPairInput(BaseModel):
    """One HRV reading and the Kp value it was taken under."""

    model_config = ConfigDict(allow_inf_nan=False)
    kp_index: float = Field(..., ge=0.0, le=9.0)
    rmssd_ms: float = Field(..., ge=0.0, le=300.0)
    sdnn_ms: float | None = Field(None, ge=0.0, le=300.0)
    lf_hf_ratio: float | None = Field(None, ge=0.0, le=20.0)
    timestamp: float | None = Field(None, ge=0.0, description="Accepted and not used.")


class HRVScanRequest(BaseModel):
    """At least three readings to correlate."""

    model_config = ConfigDict(allow_inf_nan=False)
    samples: list[HRVPairInput] = Field(..., min_length=3)


class HRVAdjustRequest(BaseModel):
    """Readings and a solar-wind speed, as the standalone client sends them."""

    model_config = ConfigDict(allow_inf_nan=False)
    samples: list[HRVPairInput] = Field(..., min_length=3)
    solar_wind_speed: float = Field(400.0, ge=0.0, le=1500.0)


def _build_report(samples: list[HRVPairInput], user_id: str) -> dict[str, Any]:
    """Correlate each reading with the Kp value it carries."""
    from fluctara.spaceweather.hrv_correlation import (
        GeomagSample,
        HRVGeomagCorrelator,
        HRVSample,
    )

    correlator = HRVGeomagCorrelator()
    # Every reading carries its own Kp, so readings are placed two alignment windows apart
    # and each pairs with exactly its own value; a supplied timestamp does not re-pair them.
    spacing = 2 * HRVGeomagCorrelator.ALIGNMENT_WINDOW_S
    for index, sample in enumerate(samples):
        position = index * spacing
        correlator.add_hrv(
            user_id, HRVSample(sample.rmssd_ms, sample.sdnn_ms, sample.lf_hf_ratio, position)
        )
        correlator.add_geomag(GeomagSample(sample.kp_index, position))
    # The request model requires three readings, so the correlator has its three pairs.
    return asdict(cast("HRVGeomagReport", correlator.analyze(user_id)))


@router.post("/scan")
def scan_hrv(
    request: HRVScanRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the Kp correlations of the supplied readings; needs the biometric choice."""
    require_biometric_choice(user_id)
    return {
        "user_id": user_id,
        "sample_count": len(request.samples),
        "report": _build_report(request.samples, user_id),
    }


@router.post("/adjust")
def adjust_hrv(request: HRVAdjustRequest, user_id: str = Depends(get_current_user_id)) -> None:
    """Answer 501: no protocol adjustment is derived from space weather.

    The body carries HRV readings, so the biometric choice is checked first.
    """
    require_biometric_choice(user_id)
    raise HTTPException(status_code=501, detail=NO_ADJUSTMENT)
