# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CGM Compatibility (Phase 6B)
"""Standalone-compatible /api/v2/cgm/* routes for Continuous Glucose Monitoring.

No glucose sensor is integrated. The only stream is the simulated one a caller
starts with ``POST /connect/simulated``: every reading carries ``simulated: true``,
and every view computed from it says so. Without that stream the views report no
readings. Pattern detection is not implemented and answers 501.

Earlier versions generated a glucose trace on the first read even when nothing was
connected and presented it as the account's data, drew the AGP percentile curves
from fixed sines unrelated to any reading, reported an estimated A1c from an
unsourced formula, and returned fixed "detected" patterns such as the dawn
phenomenon with made-up confidences.

**Per-account isolation.** The connection state, the alert thresholds and the
simulated stream are per account, keyed by the authenticated caller. One account
can neither read nor mutate another's CGM session.
"""

from __future__ import annotations

import math
import time
from datetime import UTC, datetime
from statistics import median, quantiles
from threading import RLock
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.devices.metabolic.cgm_reports import TARGET_HIGH, TARGET_LOW

router = APIRouter(prefix="/api/v2/cgm", tags=["cgm"])

_LOCK = RLock()

_DEFAULT_SETTINGS: dict[str, Any] = {
    "low_threshold_mg_dl": 70,
    "high_threshold_mg_dl": 180,
    "alert_volume": 0.6,
}
_SIMULATED_HOURS = 24


def _new_session() -> dict[str, Any]:
    """Return a fresh, disconnected CGM session with default thresholds."""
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


def _simulated_trace(now: float) -> list[dict[str, Any]]:
    """Generate 24 hours of labelled simulated 5-minute readings ending at ``now``."""
    samples = _SIMULATED_HOURS * 12
    return [
        {
            "timestamp": now - (samples - i) * 300,
            "value_mg_dl": round(110 + 25 * math.sin(i / 12.0) + 8 * math.cos(i / 5.0), 1),
            "simulated": True,
        }
        for i in range(samples)
    ]


def _time_zone(name: str) -> ZoneInfo:
    """Return the IANA time zone ``name``; an unknown or malformed name is a 422."""
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise HTTPException(422, f"Unknown time zone: {name}") from None


def _utc_iso(timestamp: float) -> str:
    """Format a Unix timestamp as an ISO 8601 UTC instant."""
    return datetime.fromtimestamp(timestamp, UTC).isoformat()


def _values(session: dict[str, Any]) -> list[float]:
    """Return the session's reading values (caller holds ``_LOCK``)."""
    return [float(r["value_mg_dl"]) for r in session["readings"]]


class CGMSettingsRequest(BaseModel):
    """Alert thresholds and volume."""

    model_config = ConfigDict(allow_inf_nan=False)
    low_threshold_mg_dl: int = Field(70, ge=40, le=120)
    high_threshold_mg_dl: int = Field(180, ge=120, le=400)
    alert_volume: float = Field(0.6, ge=0.0, le=1.0)


@router.get("/status")
def cgm_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Report the caller's connection and reading count; only a simulated source exists."""
    session = _session_for(user_id)
    with _LOCK:
        return {
            "service": "CGM Visualisation",
            "phase": 6,
            "available": True,
            "connected": session["connected"],
            "device_type": session["device_type"],
            "reading_count": len(session["readings"]),
            "sensor_integration": "not_integrated",
        }


@router.post("/connect/simulated")
def connect_simulated(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Start the caller's simulated stream with 24 hours of labelled readings."""
    session = _session_for(user_id)
    with _LOCK:
        session["connected"] = True
        session["device_type"] = "simulated"
        if not session["readings"]:
            session["readings"] = _simulated_trace(time.time())
        count = len(session["readings"])
    return {"connected": True, "device_type": "simulated", "readings_seeded": count}


@router.post("/disconnect")
def disconnect_cgm(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Disconnect and discard the simulated stream."""
    session = _session_for(user_id)
    with _LOCK:
        session["connected"] = False
        session["device_type"] = None
        session["readings"] = []
    return {"disconnected": True}


@router.get("/current")
def get_current_reading(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return the latest simulated reading; none is 404."""
    session = _session_for(user_id)
    with _LOCK:
        readings = session["readings"]
        if not readings:
            raise HTTPException(404, "No readings available")
        last = readings[-1]
    return {"timestamp": last["timestamp"], "value_mg_dl": last["value_mg_dl"], "simulated": True}


@router.get("/readings")
def list_readings(
    limit: int = Query(100, ge=1, le=10_000), user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Return up to ``limit`` of the latest readings."""
    session = _session_for(user_id)
    with _LOCK:
        readings = session["readings"]
        return {"readings": readings[-limit:], "count": min(len(readings), limit)}


@router.get("/statistics")
def get_statistics(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Summarise the readings with the glucose management indicator; none is unavailable."""
    session = _session_for(user_id)
    with _LOCK:
        values = _values(session)
    if not values:
        return {"available": False}
    avg = sum(values) / len(values)
    return {
        "available": True,
        "mean_mg_dl": round(avg, 2),
        "min_mg_dl": round(min(values), 2),
        "max_mg_dl": round(max(values), 2),
        "samples": len(values),
        # Glucose management indicator (Bergenstal et al. 2018): 3.31 + 0.02392 × mean.
        "gmi_percent": round(3.31 + 0.02392 * avg, 2),
        "simulated": True,
    }


@router.get("/chart")
def get_chart_data(
    hours: int = Query(24, ge=1, le=24 * 90), user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Return the readings from the last ``hours`` as chart points."""
    session = _session_for(user_id)
    cutoff = time.time() - hours * 3600
    with _LOCK:
        points = [
            {"t": float(r["timestamp"]), "v": float(r["value_mg_dl"])}
            for r in session["readings"]
            if float(r["timestamp"]) >= cutoff
        ]
    return {"hours": hours, "points": points, "simulated": bool(points)}


@router.get("/agp")
def get_ambulatory_glucose_profile(
    tz: str = Query("UTC", max_length=64, description="IANA time zone of the hour axis"),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Compute hourly median and quartile curves from the readings; an empty hour is null.

    An ambulatory glucose profile is read by local clock time, so readings are grouped by
    their hour in ``tz`` (default UTC), including daylight-saving changes within the window;
    the answer names the zone in ``time_zone``.
    """
    zone = _time_zone(tz)
    session = _session_for(user_id)
    with _LOCK:
        readings = list(session["readings"])
    by_hour: dict[int, list[float]] = {hour: [] for hour in range(24)}
    for reading in readings:
        hour = datetime.fromtimestamp(float(reading["timestamp"]), zone).hour
        by_hour[hour].append(float(reading["value_mg_dl"]))
    median_curve: list[float | None] = []
    p25_curve: list[float | None] = []
    p75_curve: list[float | None] = []
    for hour in range(24):
        values = by_hour[hour]
        if len(values) < 2:
            median_curve.append(round(values[0], 2) if values else None)
            p25_curve.append(None)
            p75_curve.append(None)
            continue
        q1, _, q3 = quantiles(values, n=4, method="inclusive")
        median_curve.append(round(median(values), 2))
        p25_curve.append(round(q1, 2))
        p75_curve.append(round(q3, 2))
    return {
        "agp_window_days": round(
            (float(readings[-1]["timestamp"]) - float(readings[0]["timestamp"])) / 86400.0, 2
        )
        if readings
        else 0.0,
        "time_zone": zone.key,
        "median_curve": median_curve,
        "p25_curve": p25_curve,
        "p75_curve": p75_curve,
        "sample_count": len(readings),
        "simulated": bool(readings),
    }


@router.get("/overlay")
def get_session_overlay(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return the last hour of readings for the session overlay."""
    session = _session_for(user_id)
    with _LOCK:
        points = [
            {"t": float(r["timestamp"]), "v": float(r["value_mg_dl"])}
            for r in session["readings"][-12:]
        ]
    return {"overlay_type": "fluctara_session", "points": points, "simulated": bool(points)}


@router.get("/daily-report")
def get_daily_report(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Report the last 288 readings (24 hours at 5 minutes); with none, time in range is null.

    The report covers the readings, not a calendar date: ``window_start`` and ``window_end``
    are the UTC instants of the first and last reading used, or null without readings.
    """
    session = _session_for(user_id)
    with _LOCK:
        readings = list(session["readings"][-288:])
    values = [float(r["value_mg_dl"]) for r in readings]
    in_range = sum(1 for v in values if TARGET_LOW <= v <= TARGET_HIGH)
    return {
        "window_start": _utc_iso(float(readings[0]["timestamp"])) if readings else None,
        "window_end": _utc_iso(float(readings[-1]["timestamp"])) if readings else None,
        "samples": len(values),
        "time_in_range_pct": round(100.0 * in_range / len(values), 1) if values else None,
        "low_events": sum(1 for v in values if v < TARGET_LOW),
        "high_events": sum(1 for v in values if v > TARGET_HIGH),
        "simulated": bool(values),
    }


@router.get("/patterns")
def get_patterns(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Answer 501: glucose pattern detection is not implemented."""
    raise HTTPException(501, "Glucose pattern detection is not implemented.")


@router.post("/alerts/{alert_index}/acknowledge")
def acknowledge_alert(
    alert_index: int, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Acknowledge one of the caller's alerts; an index out of range is not acknowledged."""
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
    """Replace the caller's alert thresholds and volume."""
    session = _session_for(user_id)
    with _LOCK:
        session["settings"].update(request.model_dump())
        return {"updated": True, "settings": dict(session["settings"])}


def erase_user_data(user_id: str) -> int:
    """Erase ``user_id``'s process-memory CGM compatibility session state."""
    with _LOCK:
        return int(_sessions.pop(user_id, None) is not None)
