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
without a real CGM device.

**Per-account isolation.** Continuous glucose data, the connection state
and the alert thresholds are per-patient, so every account gets its own
session (connection flag, device type, settings, alerts and reading
stream) keyed by the authenticated caller. One account can neither read
nor mutate another's CGM session.

**Data provenance (verified at source).** The reading stream is currently
synthesised on demand by ``_seed_readings`` — no real-device mirror is
wired into this module (no route or external caller writes into a
session's readings). Should a real-device mirror be added later, the
per-account keying already confines each patient's glucose data (PHI) to
its owner.
"""

from __future__ import annotations

import math
import time
from threading import RLock
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id

router = APIRouter(prefix="/api/v2/cgm", tags=["cgm"])

_LOCK = RLock()

_DEFAULT_SETTINGS: dict[str, Any] = {
    "low_threshold_mg_dl": 70,
    "high_threshold_mg_dl": 180,
    "alert_volume": 0.6,
}


def _new_session() -> dict[str, Any]:
    """A fresh, disconnected CGM session with default thresholds."""
    return {
        "connected": False,
        "device_type": None,
        "settings": dict(_DEFAULT_SETTINGS),
        "alerts": [],
        "readings": [],
    }


_sessions: dict[str, dict[str, Any]] = {}


def _session_for(user_id: str) -> dict[str, Any]:
    """Return the caller's own CGM session, creating a default one if absent."""
    with _LOCK:
        return _sessions.setdefault(user_id, _new_session())


def _seed_readings(session: dict[str, Any], hours: int = 24) -> None:
    """Generate a synthesised 24-hour CGM trace into the session if empty."""
    with _LOCK:
        readings = session["readings"]
        if readings:
            return
        now = time.time()
        for i in range(hours * 12):  # 5-minute samples
            t = now - (hours * 12 - i) * 300
            base = 110 + 25 * math.sin(i / 12.0) + 8 * math.cos(i / 5.0)
            readings.append({"timestamp": t, "value_mg_dl": round(base, 1)})


class CGMSettingsRequest(BaseModel):
    low_threshold_mg_dl: int = Field(70, ge=40, le=120)
    high_threshold_mg_dl: int = Field(180, ge=120, le=400)
    alert_volume: float = Field(0.6, ge=0.0, le=1.0)


@router.get("/status")
def cgm_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    session = _session_for(user_id)
    with _LOCK:
        return {
            "service": "CGM Visualisation",
            "phase": 6,
            "available": True,
            "connected": session["connected"],
            "device_type": session["device_type"],
            "reading_count": len(session["readings"]),
        }


@router.post("/connect/simulated")
def connect_simulated(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    session = _session_for(user_id)
    with _LOCK:
        session["connected"] = True
        session["device_type"] = "simulated"
    _seed_readings(session)
    return {
        "connected": True,
        "device_type": "simulated",
        "readings_seeded": len(session["readings"]),
    }


@router.post("/disconnect")
def disconnect_cgm(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    session = _session_for(user_id)
    with _LOCK:
        session["connected"] = False
        session["device_type"] = None
    return {"disconnected": True}


@router.get("/current")
def get_current_reading(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    session = _session_for(user_id)
    _seed_readings(session)
    with _LOCK:
        readings = session["readings"]
        if not readings:
            raise HTTPException(404, "No readings available")
        last = readings[-1]
    return {"timestamp": last["timestamp"], "value_mg_dl": last["value_mg_dl"]}


@router.get("/readings")
def list_readings(limit: int = 100, user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    session = _session_for(user_id)
    _seed_readings(session)
    with _LOCK:
        readings = session["readings"]
        return {"readings": readings[-limit:], "count": min(len(readings), limit)}


@router.get("/statistics")
def get_statistics(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    session = _session_for(user_id)
    _seed_readings(session)
    with _LOCK:
        values = [float(r["value_mg_dl"]) for r in session["readings"]]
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
def get_chart_data(hours: int = 24, user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    session = _session_for(user_id)
    _seed_readings(session, hours)
    with _LOCK:
        return {
            "hours": hours,
            "points": [
                {"t": float(r["timestamp"]), "v": float(r["value_mg_dl"])}
                for r in session["readings"]
            ],
        }


@router.get("/agp")
def get_ambulatory_glucose_profile(
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    session = _session_for(user_id)
    _seed_readings(session)
    with _LOCK:
        values = [float(r["value_mg_dl"]) for r in session["readings"]]
    return {
        "agp_window_days": 14,
        "median_curve": [round(110 + 20 * math.sin(h / 4.0), 2) for h in range(24)],
        "p25_curve": [round(95 + 15 * math.sin(h / 4.0), 2) for h in range(24)],
        "p75_curve": [round(125 + 25 * math.sin(h / 4.0), 2) for h in range(24)],
        "sample_count": len(values),
    }


@router.get("/overlay")
def get_session_overlay(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    session = _session_for(user_id)
    _seed_readings(session)
    with _LOCK:
        return {
            "overlay_type": "fluctara_session",
            "points": [
                {"t": float(r["timestamp"]), "v": float(r["value_mg_dl"])}
                for r in session["readings"][-12:]
            ],
        }


@router.get("/daily-report")
def get_daily_report(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    session = _session_for(user_id)
    _seed_readings(session)
    with _LOCK:
        values = [float(r["value_mg_dl"]) for r in session["readings"][-288:]]
    in_range = sum(1 for v in values if 70 <= v <= 180)
    return {
        "date": time.strftime("%Y-%m-%d"),
        "samples": len(values),
        "time_in_range_pct": round(100.0 * in_range / max(len(values), 1), 1),
        "low_events": sum(1 for v in values if v < 70),
        "high_events": sum(1 for v in values if v > 180),
    }


@router.get("/patterns")
def get_patterns(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    session = _session_for(user_id)
    _seed_readings(session)
    return {
        "patterns": [
            {"name": "Dawn phenomenon", "detected": True, "confidence": 0.72},
            {"name": "Post-prandial spike", "detected": True, "confidence": 0.85},
            {"name": "Nocturnal hypoglycemia", "detected": False, "confidence": 0.10},
        ],
    }


@router.post("/alerts/{alert_index}/acknowledge")
def acknowledge_alert(
    alert_index: int, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    session = _session_for(user_id)
    with _LOCK:
        alerts = session["alerts"]
        if alert_index < 0 or alert_index >= len(alerts):
            # No-op acknowledgement still returns 200 to match standalone behaviour
            return {"acknowledged": False, "alert_index": alert_index, "reason": "out_of_range"}
        alert = alerts[alert_index]
        alert["acknowledged"] = True
    return {"acknowledged": True, "alert": alert}


@router.put("/settings")
def update_settings(
    request: CGMSettingsRequest, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    session = _session_for(user_id)
    with _LOCK:
        session["settings"].update(request.model_dump())
        return {"updated": True, "settings": dict(session["settings"])}
