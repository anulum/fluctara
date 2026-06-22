# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Apollo Neuro Compatibility (Phase 13)
"""Standalone-compatible /api/v1/apollo/* routes for Apollo Neuro vibrotactile device.

In-memory device + session store. The standalone client can drive the full
Vibe lifecycle without hardware; real BLE adapter integration plugs in later.
"""

from __future__ import annotations

import time
import uuid
from threading import RLock
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id

router = APIRouter(prefix="/api/v1/apollo", tags=["apollo"])

_LOCK = RLock()
_devices: dict[str, dict[str, Any]] = {}
_sessions: dict[str, dict[str, Any]] = {}

_VIBES: dict[str, dict[str, Any]] = {
    "energy": {"name": "Energy & Wake Up", "default_intensity": 0.5, "duration_min": 15},
    "social": {"name": "Social & Open", "default_intensity": 0.4, "duration_min": 20},
    "clear_focused": {"name": "Clear & Focused", "default_intensity": 0.4, "duration_min": 30},
    "rebuild_recover": {"name": "Rebuild & Recover", "default_intensity": 0.3, "duration_min": 60},
    "meditation_mindfulness": {
        "name": "Meditation & Mindfulness",
        "default_intensity": 0.3,
        "duration_min": 30,
    },
    "relax_unwind": {"name": "Relax & Unwind", "default_intensity": 0.3, "duration_min": 30},
    "sleep_renew": {"name": "Sleep & Renew", "default_intensity": 0.2, "duration_min": 30},
}

_RECOMMENDATIONS: dict[tuple[str, str], str] = {
    ("stressed", "morning"): "clear_focused",
    ("stressed", "afternoon"): "relax_unwind",
    ("stressed", "evening"): "relax_unwind",
    ("stressed", "night"): "sleep_renew",
    ("tired", "morning"): "energy",
    ("tired", "afternoon"): "energy",
    ("tired", "evening"): "rebuild_recover",
    ("tired", "night"): "sleep_renew",
    ("unfocused", "morning"): "clear_focused",
    ("unfocused", "afternoon"): "clear_focused",
    ("unfocused", "evening"): "meditation_mindfulness",
    ("unfocused", "night"): "meditation_mindfulness",
    ("anxious", "morning"): "meditation_mindfulness",
    ("anxious", "afternoon"): "relax_unwind",
    ("anxious", "evening"): "relax_unwind",
    ("anxious", "night"): "sleep_renew",
}


class DeviceConnectRequest(BaseModel):
    device_address: str | None = None


class ApolloVibeRequest(BaseModel):
    vibe: str
    intensity: float = Field(0.5, ge=0.0, le=1.0)
    duration_minutes: int = Field(15, ge=1, le=120)


class SessionStopRequest(BaseModel):
    session_id: str


class ApolloIntensityRequest(BaseModel):
    session_id: str
    intensity: float = Field(..., ge=0.0, le=1.0)


@router.post("/scan")
def scan_apollo_devices() -> dict[str, Any]:
    return {
        "devices": [
            {
                "device_id": "ap_stub_1",
                "address": "AA:BB:CC:DD:EE:01",
                "rssi": -55,
                "model": "Apollo Neuro",
            }
        ],
        "count": 1,
    }


@router.post("/connect")
def connect_apollo(
    request: DeviceConnectRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    device_id = f"ap_{uuid.uuid4().hex[:10]}"
    with _LOCK:
        _devices[device_id] = {
            "device_id": device_id,
            "user_id": user_id,
            "address": request.device_address or "AA:BB:CC:DD:EE:01",
            "connected_at": time.time(),
        }
    return {"connected": True, "device_id": device_id}


@router.post("/disconnect")
def disconnect_apollo(device_id: str | None = None) -> dict[str, Any]:
    with _LOCK:
        if device_id and device_id in _devices:
            del _devices[device_id]
            return {"disconnected": True, "device_id": device_id}
        if not device_id:
            n = len(_devices)
            _devices.clear()
            return {"disconnected": True, "removed_count": n}
    raise HTTPException(status_code=404, detail="Device not found")


@router.get("/vibes")
def get_apollo_vibes() -> dict[str, Any]:
    return {"vibes": [{"id": vid, **payload} for vid, payload in _VIBES.items()]}


@router.post("/vibe/start")
def start_apollo_vibe(
    request: ApolloVibeRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    if request.vibe not in _VIBES:
        raise HTTPException(status_code=400, detail=f"Unknown vibe: {request.vibe}")
    session_id = f"avs_{uuid.uuid4().hex[:10]}"
    with _LOCK:
        _sessions[session_id] = {
            "session_id": session_id,
            "user_id": user_id,
            "vibe": request.vibe,
            "intensity": request.intensity,
            "duration_minutes": request.duration_minutes,
            "started_at": time.time(),
            "stopped_at": None,
        }
    return _sessions[session_id]


@router.post("/vibe/stop")
def stop_apollo_vibe(request: SessionStopRequest) -> dict[str, Any]:
    with _LOCK:
        session = _sessions.get(request.session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")
        session["stopped_at"] = time.time()
        session["duration_seconds"] = session["stopped_at"] - session["started_at"]
    return {"status": "stopped", "summary": session}


@router.post("/intensity")
def adjust_apollo_intensity(request: ApolloIntensityRequest) -> dict[str, Any]:
    with _LOCK:
        session = _sessions.get(request.session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")
        session["intensity"] = request.intensity
    return {"adjusted": True, "session_id": request.session_id, "intensity": request.intensity}


@router.get("/session/{session_id}")
def get_apollo_session(session_id: str) -> dict[str, Any]:
    with _LOCK:
        session = _sessions.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return session


@router.get("/recommend")
def get_apollo_recommendation(
    state: str = Query(..., description="Current state: stressed, tired, unfocused, anxious"),
    time_of_day: str = Query(..., description="Time: morning, afternoon, evening, night"),
    hrv: float | None = None,
    stress: float | None = None,
) -> dict[str, Any]:
    vibe_id = _RECOMMENDATIONS.get((state, time_of_day), "clear_focused")
    vibe = _VIBES[vibe_id]
    return {
        "recommended_vibe": vibe_id,
        "vibe_details": vibe,
        "context": {"state": state, "time_of_day": time_of_day, "hrv": hrv, "stress": stress},
    }
