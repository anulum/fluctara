# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Open Local Thermal, EGG & Sweat Microfluidics API Routes
"""Thermal, EGG, and sweat microfluidics routes under ``/api/v1/measure-qualifications``.

Exposes hardware reference profiles (honestly distinguishing BLE GATT parsers
marked ``ADAPTER_IMPLEMENTED_UNQUALIFIED`` from analysis-only EGG and sweat
contracts marked ``NOT_INTEGRATED``) alongside ``PUR-BIOMETRIC``-gated endpoints
for 4-minute epigastric 0.05 Hz EGG slow-wave analysis and sweat microfluidic
hydration/electrolyte state evaluation. Device modules are imported lazily inside
handlers so importing this router never triggers heavy device or scientific stacks.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice

router = APIRouter(prefix="/thermal-biochem")


class EggRequest(BaseModel):
    """Request body for epigastric 0.05 Hz (3 cpm) EGG slow-wave analysis."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    egg_uv: list[float] = Field(..., min_length=240, max_length=65_536)
    sampling_rate_hz: float = Field(..., ge=1.0, le=1000.0)


class SweatRequest(BaseModel):
    """Request body for microfluidic sweat-rate and electrolyte hydration evaluation."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    sweat_rate_ml_h: float
    sodium_mmol_l: float
    fluid_loss_ml: float
    potassium_mmol_l: float | None = None


@router.get("/profiles")
def thermal_biochem_profiles() -> dict[str, Any]:
    """Return open local thermal, EGG, and sweat microfluidic hardware profiles."""
    from fluctara.devices.biochemical.egg import EGG_DEVICE_PROFILE
    from fluctara.devices.biochemical.sweat import SWEAT_DEVICE_PROFILES
    from fluctara.devices.thermal.core_temp import THERMAL_DEVICE_PROFILES

    return {
        "thermal_profiles": [asdict(profile) for profile in THERMAL_DEVICE_PROFILES],
        "egg_profile": asdict(EGG_DEVICE_PROFILE),
        "sweat_profiles": [asdict(profile) for profile in SWEAT_DEVICE_PROFILES],
    }


@router.post("/egg")
def analyse_egg_route(
    req: EggRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Extract dominant 0.05 Hz gastric slow-wave frequency and rhythm regime."""
    require_biometric_choice(user_id)
    from fluctara.devices.biochemical.egg import analyse_egg

    try:
        result = analyse_egg(req.egg_uv, sampling_rate_hz=req.sampling_rate_hz)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid epigastric EGG waveform, duration, or variance.",
        ) from exc
    return asdict(result)


@router.post("/sweat")
def evaluate_sweat_route(
    req: SweatRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Evaluate microfluidic sweat rate, cumulative sodium loss, and electrolyte state."""
    require_biometric_choice(user_id)
    from fluctara.devices.biochemical.sweat import evaluate_sweat_microfluidics

    try:
        result = evaluate_sweat_microfluidics(
            sweat_rate_ml_h=req.sweat_rate_ml_h,
            sodium_mmol_l=req.sodium_mmol_l,
            fluid_loss_ml=req.fluid_loss_ml,
            potassium_mmol_l=req.potassium_mmol_l,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Sweat microfluidic metrics lie outside physiological bounds.",
        ) from exc
    return asdict(result)
