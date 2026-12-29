# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CGM Reports
"""Continuous glucose monitoring reports.

Continuous-glucose monitoring report endpoints. Single responsibility: CGM reading
summary, hourly profile, CSV export and the glucose-based protocol adaptation rule.

Previously bundled in `cgp.py`.
Engine (`fluctara.devices.metabolic.cgm_reports`) imports lazily
inside `_get_cgm` — contract covered by
`tests/unit/test_startup.py::test_cgmreports_defers_engine`.

No glucose sensor is integrated. `/adaptation` applies its rule only to a
reading the caller supplies and answers 501 without one; earlier versions drew a
random glucose value and trend on every request and reported hypoglycaemia or
hyperglycaemia from it. The rule's thresholds are the consensus time-in-range
bounds; its actions are this application's rule and are reported as such, with no
detection claim and no session-timing advice. `/demo-readings` returns a fixed,
labelled demonstration day. The summary, hourly profile and export work on the
readings in the request.
"""

from __future__ import annotations

import math
from dataclasses import asdict
from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.export_accounting import charges_export_unit
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.devices.catalog import DeviceType
from fluctara.devices.provider_integration import (
    ProviderIntegrationUnavailable,
    catalogue_requirement,
)
from fluctara.first_use import made_once

if TYPE_CHECKING:
    from fluctara.devices.metabolic.cgm_reports import CGMReportBuilder, GlucoseReading


cgm_router = APIRouter(prefix="/api/v1/cgm", tags=["cgm"])

#: Where the adaptation thresholds come from and what the actions are not.
ADAPTATION_BASIS = (
    "70 and 180 mg/dL bound the target range of the International Consensus on Time in Range "
    "(Battelino et al., Diabetes Care 2019;42:1593-1603). The protocol actions are this "
    "application's rule, not medical guidance."
)
_cgm: CGMReportBuilder | None = None


@made_once
def _get_cgm() -> CGMReportBuilder:
    """Return the report builder, importing the engine on first use."""
    global _cgm
    if _cgm is None:
        from fluctara.devices.metabolic.cgm_reports import CGMReportBuilder

        _cgm = CGMReportBuilder()
    return _cgm


class CGMReading(BaseModel):
    """One caller-supplied glucose reading; the value must be a finite number."""

    model_config = ConfigDict(allow_inf_nan=False)

    value_mg_dl: float
    timestamp: str = ""
    device: str = "unknown"


class CGMReadingsRequest(BaseModel):
    """Readings to summarise, profile or export."""

    readings: list[CGMReading]


def _glucose_readings(request: CGMReadingsRequest) -> list[GlucoseReading]:
    """Convert validated request readings into engine readings."""
    from fluctara.devices.metabolic.cgm_reports import GlucoseReading

    return [GlucoseReading(r.value_mg_dl, r.timestamp, r.device) for r in request.readings]


class CGMAdaptationRequest(BaseModel):
    """The current glucose reading and its trend; both are optional."""

    model_config = ConfigDict(allow_inf_nan=False)

    glucose_mg_dl: float | None = Field(None, gt=0, le=1000, description="Current reading")
    trend: Literal["rising", "falling", "stable"] | None = None


@cgm_router.post("/adaptation")
async def cgm_adaptation(
    req: CGMAdaptationRequest, user_id: str = Depends(get_current_user_id)
) -> Any:
    """Apply the glucose-based protocol rule to a supplied reading; 501 without one.

    The reading travels in the request body, not the query string, so proxies and access logs
    do not keep it, and it needs the biometric choice. The answer states the reading's
    position against the consensus target range and the protocol action this application's
    rule takes for it, with ``basis`` naming both.
    """
    from fluctara.devices.metabolic.cgm_reports import TARGET_HIGH, TARGET_LOW

    glucose_mg_dl, trend = req.glucose_mg_dl, req.trend

    if glucose_mg_dl is None:
        raise ProviderIntegrationUnavailable(
            "cgm",
            "Reading the current glucose value",
            "No glucose sensor is integrated; pass glucose_mg_dl and trend from a reading. "
            f"{catalogue_requirement(DeviceType.DEXCOM)} "
            f"{catalogue_requirement(DeviceType.FREESTYLE_LIBRE)}",
        )
    require_biometric_choice(user_id)
    adaptation: dict[str, Any] = {
        "current_glucose_mg_dl": glucose_mg_dl,
        "trend": trend,
        "source": "caller_supplied",
        "basis": ADAPTATION_BASIS,
    }
    if glucose_mg_dl < TARGET_LOW:
        adaptation["glucose_range"] = "below_range"
        adaptation["protocol_action"] = "pause"
        adaptation["recommendation"] = f"Below {TARGET_LOW:g} mg/dL: the rule pauses entrainment"
    elif glucose_mg_dl > TARGET_HIGH:
        adaptation["glucose_range"] = "above_range"
        adaptation["protocol_action"] = "shift_alpha"
        adaptation["recommendation"] = (
            f"Above {TARGET_HIGH:g} mg/dL: the rule shifts to alpha-band protocols"
        )
    else:
        adaptation["glucose_range"] = "in_range"
        adaptation["protocol_action"] = "continue"
        adaptation["recommendation"] = (
            f"Within {TARGET_LOW:g}-{TARGET_HIGH:g} mg/dL: the rule continues the session"
        )
    return adaptation


@cgm_router.post("/demo-readings")
async def cgm_demo_readings() -> Any:
    """Return a fixed, labelled demonstration day of 15-minute readings."""
    readings = []
    for h in range(24):
        for m in (0, 15, 30, 45):
            base = 100 + 20 * (1 if 7 <= h <= 9 or 12 <= h <= 14 or 18 <= h <= 20 else 0)
            value = round(base + 6.0 * math.sin((h * 60 + m) / 97.0), 1)
            readings.append(
                {
                    "value_mg_dl": value,
                    "timestamp": f"2026-03-31T{h:02d}:{m:02d}:00Z",
                    "device": "demo_cgm",
                }
            )
    return {"count": len(readings), "readings": readings, "simulated": True}


@cgm_router.post("/summary")
async def cgm_summary(req: CGMReadingsRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Summarise the supplied readings; glucose readings need the biometric choice."""
    require_biometric_choice(user_id)
    summary = _get_cgm().summarize(_glucose_readings(req))
    return asdict(summary) if summary else {"error": "No readings"}


@cgm_router.post("/hourly")
async def cgm_hourly(req: CGMReadingsRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Average the supplied readings by hour; hours without readings are null.

    Glucose readings need the biometric choice.
    """
    require_biometric_choice(user_id)
    return _get_cgm().hourly_profile(_glucose_readings(req))


@cgm_router.post("/export/csv")
@charges_export_unit("/api/v1/cgm/export/csv")
async def cgm_export_csv(
    req: CGMReadingsRequest, user_id: str = Depends(get_current_user_id)
) -> Any:
    """Export caller-supplied CGM readings as CSV; charges one export unit on success.

    Glucose readings need the biometric choice; a refusal charges nothing.
    """
    require_biometric_choice(user_id)
    from fastapi.responses import PlainTextResponse

    return PlainTextResponse(_get_cgm().export_csv(_glucose_readings(req)), media_type="text/csv")
