# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CGM Reports
"""Continuous-glucose monitoring report endpoints. Single
responsibility: CGM reading ingest, summary, hourly profile, and
CSV export.

Previously bundled in `cgp.py`; split per SHARED_CONTEXT rule 10.
Engine (`fluctara.devices.metabolic.cgm_reports`) imports lazily
inside `_get_cgm` — contract covered by
`tests/unit/test_startup.py::test_cgmreports_defers_engine`.

The `/adaptation` + `/demo-readings` endpoints use `random.gauss`
to simulate readings for UI demos; this is intentional (flagged
by the response key `device: "demo_cgm"` and the generic
`current_glucose_mg_dl` trend banner). Not a physical sensor
model — it is a simulated demo stream.
"""

from __future__ import annotations

import random
from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter
from pydantic import BaseModel

from fluctara.api.v1.export_accounting import charges_export_unit

if TYPE_CHECKING:
    from fluctara.devices.metabolic.cgm_reports import CGMReportBuilder


cgm_router = APIRouter(prefix="/api/v1/cgm", tags=["cgm"])
_cgm: CGMReportBuilder | None = None


def _get_cgm() -> CGMReportBuilder:
    global _cgm
    if _cgm is None:
        from fluctara.devices.metabolic.cgm_reports import CGMReportBuilder

        _cgm = CGMReportBuilder()
    return _cgm


class CGMReadingsRequest(BaseModel):
    readings: list[dict[str, Any]]


@cgm_router.get("/adaptation")
async def cgm_adaptation() -> Any:
    """Glucose-based entrainment protocol adaptation recommendations."""
    from fluctara.devices.metabolic.cgm_reports import TARGET_HIGH, TARGET_LOW

    glucose = round(random.gauss(105, 15), 1)
    trend = random.choice(["rising", "falling", "stable"])
    adaptation: dict[str, Any] = {
        "current_glucose_mg_dl": glucose,
        "trend": trend,
    }
    if glucose < TARGET_LOW:
        adaptation["recommendation"] = "Hypoglycaemia detected — pause entrainment, alert user"
        adaptation["protocol_action"] = "pause"
        adaptation["severity"] = "critical"
    elif glucose > TARGET_HIGH:
        adaptation["recommendation"] = "Hyperglycaemia — shift to calming alpha protocols"
        adaptation["protocol_action"] = "shift_alpha"
        adaptation["severity"] = "warning"
    else:
        adaptation["recommendation"] = "Glucose in range — standard entrainment"
        adaptation["protocol_action"] = "continue"
        adaptation["severity"] = "normal"
    if trend == "falling":
        adaptation["optimal_session_window"] = "post-meal 60–90 min"
    elif trend == "stable":
        adaptation["optimal_session_window"] = "anytime"
    else:
        adaptation["optimal_session_window"] = "wait 30 min"
    return adaptation


@cgm_router.post("/demo-readings")
async def cgm_demo_readings() -> Any:
    """Generate 24h of simulated CGM readings for demonstration."""
    readings = []
    for h in range(24):
        for m in (0, 15, 30, 45):
            base = 100 + 20 * (1 if 7 <= h <= 9 or 12 <= h <= 14 or 18 <= h <= 20 else 0)
            value = round(max(50, min(300, random.gauss(base, 12))), 1)
            readings.append(
                {
                    "value_mg_dl": value,
                    "timestamp": f"2026-03-31T{h:02d}:{m:02d}:00Z",
                    "device": "demo_cgm",
                }
            )
    return {"count": len(readings), "readings": readings}


@cgm_router.post("/summary")
async def cgm_summary(req: CGMReadingsRequest) -> Any:
    from fluctara.devices.metabolic.cgm_reports import GlucoseReading

    readings = [
        GlucoseReading(r["value_mg_dl"], r.get("timestamp", ""), r.get("device", "unknown"))
        for r in req.readings
    ]
    summary = _get_cgm().summarize(readings)
    return asdict(summary) if summary else {"error": "No readings"}


@cgm_router.post("/hourly")
async def cgm_hourly(req: CGMReadingsRequest) -> Any:
    from fluctara.devices.metabolic.cgm_reports import GlucoseReading

    readings = [
        GlucoseReading(r["value_mg_dl"], r.get("timestamp", ""), r.get("device", "unknown"))
        for r in req.readings
    ]
    return _get_cgm().hourly_profile(readings)


@cgm_router.post("/export/csv")
@charges_export_unit("/api/v1/cgm/export/csv")
async def cgm_export_csv(req: CGMReadingsRequest) -> Any:
    """Export caller-supplied CGM readings as CSV; charges one export unit on success."""
    from fastapi.responses import PlainTextResponse

    from fluctara.devices.metabolic.cgm_reports import GlucoseReading

    readings = [
        GlucoseReading(r["value_mg_dl"], r.get("timestamp", ""), r.get("device", "unknown"))
        for r in req.readings
    ]
    return PlainTextResponse(_get_cgm().export_csv(readings), media_type="text/csv")
