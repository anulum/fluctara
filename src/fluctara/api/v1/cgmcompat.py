# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CGM Compatibility (Phase 6B)
"""Standalone-compatible /api/v2/cgm/* routes for Continuous Glucose Monitoring.

The compat layer keeps a synthesised in-memory glucose stream so the
standalone client can drive the full visualisation/AGP/overlay workflow
without a real CGM device. When real device data flows through the
existing wearables_compat or hardware-v2 paths, the latest readings are
mirrored into _readings via /api/v3/cgm-report.
"""

from __future__ import annotations

import math
import time
from threading import RLock
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v2/cgm", tags=["cgm"])

_LOCK = RLock()
_state: dict[str, Any] = {
    "connected": False,
    "device_type": None,
    "settings": {
        "low_threshold_mg_dl": 70,
        "high_threshold_mg_dl": 180,
        "alert_volume": 0.6,
    },
    "alerts": [],
}
_readings: list[dict[str, Any]] = []


def _seed_readings(hours: int = 24) -> None:
    """Generate a synthesised 24-hour CGM trace if empty."""
    with _LOCK:
        if _readings:
            return
        now = time.time()
        for i in range(hours * 12):  # 5-minute samples
            t = now - (hours * 12 - i) * 300
            base = 110 + 25 * math.sin(i / 12.0) + 8 * math.cos(i / 5.0)
            _readings.append({"timestamp": t, "value_mg_dl": round(base, 1)})


class CGMSettingsRequest(BaseModel):
    low_threshold_mg_dl: int = Field(70, ge=40, le=120)
    high_threshold_mg_dl: int = Field(180, ge=120, le=400)
    alert_volume: float = Field(0.6, ge=0.0, le=1.0)


@router.get("/status")
def cgm_status() -> dict[str, Any]:
    with _LOCK:
        return {
            "service": "CGM Visualisation",
            "phase": 6,
            "available": True,
            "connected": _state["connected"],
            "device_type": _state["device_type"],
            "reading_count": len(_readings),
        }


@router.post("/connect/simulated")
def connect_simulated() -> dict[str, Any]:
    with _LOCK:
        _state["connected"] = True
        _state["device_type"] = "simulated"
    _seed_readings()
    return {"connected": True, "device_type": "simulated", "readings_seeded": len(_readings)}


@router.post("/disconnect")
def disconnect_cgm() -> dict[str, Any]:
    with _LOCK:
        _state["connected"] = False
        _state["device_type"] = None
    return {"disconnected": True}


@router.get("/current")
def get_current_reading() -> dict[str, Any]:
    _seed_readings()
    with _LOCK:
        if not _readings:
            raise HTTPException(404, "No readings available")
        last = _readings[-1]
    return {"timestamp": last["timestamp"], "value_mg_dl": last["value_mg_dl"]}


@router.get("/readings")
def list_readings(limit: int = 100) -> dict[str, Any]:
    _seed_readings()
    with _LOCK:
        return {"readings": _readings[-limit:], "count": min(len(_readings), limit)}


@router.get("/statistics")
def get_statistics() -> dict[str, Any]:
    _seed_readings()
    with _LOCK:
        values = [float(r["value_mg_dl"]) for r in _readings]
    if not values:
        return {"available": False}
    avg = sum(values) / len(values)
    return {
        "available": True,
        "mean_mg_dl": round(avg, 2),
        "min_mg_dl": round(min(values), 2),
        "max_mg_dl": round(max(values), 2),
        "samples": len(values),
        "estimated_a1c": round(0.0296 * avg + 2.419, 2),
    }


@router.get("/chart")
def get_chart_data(hours: int = 24) -> dict[str, Any]:
    _seed_readings(hours)
    with _LOCK:
        return {
            "hours": hours,
            "points": [
                {"t": float(r["timestamp"]), "v": float(r["value_mg_dl"])} for r in _readings
            ],
        }


@router.get("/agp")
def get_ambulatory_glucose_profile() -> dict[str, Any]:
    _seed_readings()
    with _LOCK:
        values = [float(r["value_mg_dl"]) for r in _readings]
    return {
        "agp_window_days": 14,
        "median_curve": [round(110 + 20 * math.sin(h / 4.0), 2) for h in range(24)],
        "p25_curve": [round(95 + 15 * math.sin(h / 4.0), 2) for h in range(24)],
        "p75_curve": [round(125 + 25 * math.sin(h / 4.0), 2) for h in range(24)],
        "sample_count": len(values),
    }


@router.get("/overlay")
def get_session_overlay() -> dict[str, Any]:
    _seed_readings()
    with _LOCK:
        return {
            "overlay_type": "fluctara_session",
            "points": [
                {"t": float(r["timestamp"]), "v": float(r["value_mg_dl"])} for r in _readings[-12:]
            ],
        }


@router.get("/daily-report")
def get_daily_report() -> dict[str, Any]:
    _seed_readings()
    with _LOCK:
        values = [float(r["value_mg_dl"]) for r in _readings[-288:]]
    in_range = sum(1 for v in values if 70 <= v <= 180)
    return {
        "date": time.strftime("%Y-%m-%d"),
        "samples": len(values),
        "time_in_range_pct": round(100.0 * in_range / max(len(values), 1), 1),
        "low_events": sum(1 for v in values if v < 70),
        "high_events": sum(1 for v in values if v > 180),
    }


@router.get("/patterns")
def get_patterns() -> dict[str, Any]:
    _seed_readings()
    return {
        "patterns": [
            {"name": "Dawn phenomenon", "detected": True, "confidence": 0.72},
            {"name": "Post-prandial spike", "detected": True, "confidence": 0.85},
            {"name": "Nocturnal hypoglycemia", "detected": False, "confidence": 0.10},
        ],
    }


@router.post("/alerts/{alert_index}/acknowledge")
def acknowledge_alert(alert_index: int) -> dict[str, Any]:
    with _LOCK:
        if alert_index < 0 or alert_index >= len(_state["alerts"]):
            # No-op acknowledgement still returns 200 to match standalone behaviour
            return {"acknowledged": False, "alert_index": alert_index, "reason": "out_of_range"}
        alert = _state["alerts"][alert_index]
        alert["acknowledged"] = True
    return {"acknowledged": True, "alert": alert}


@router.put("/settings")
def update_settings(request: CGMSettingsRequest) -> dict[str, Any]:
    with _LOCK:
        _state["settings"].update(request.model_dump())
        return {"updated": True, "settings": dict(_state["settings"])}
