# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — FocusCalm Compatibility (Phase 13)
"""Standalone-compatible /api/v1/focuscalm/* routes for the FocusCalm EEG device.

The routes mirror the standalone exact contract. State (devices, sessions,
calibration) lives in an in-memory store keyed by user/session id. Real
device IO is delegated to FocusCalmAdapter when present, otherwise the
endpoints return synthesised metrics so the standalone client can run end
to end against FLUCTARA without hardware.
"""

from __future__ import annotations

import math
import time
import uuid
from threading import RLock
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id

router = APIRouter(prefix="/api/v1/focuscalm", tags=["focuscalm"])

_LOCK = RLock()
_devices: dict[str, dict[str, Any]] = {}
_sessions: dict[str, dict[str, Any]] = {}
_calibrations: dict[str, dict[str, Any]] = {}


class DeviceConnectRequest(BaseModel):
    device_serial: str | None = None


class CalibrateRequest(BaseModel):
    duration_seconds: int = Field(60, ge=10, le=600)


class FocusCalmSessionRequest(BaseModel):
    device_id: str
    session_type: str = Field("focus", pattern="^(focus|calm|both)$")


class SessionStopRequest(BaseModel):
    session_id: str


@router.post("/scan")
def scan_focuscalm_devices() -> dict[str, Any]:
    """Synthesised scan; returns one stub device for client compatibility."""
    return {
        "available": True,
        "devices": [
            {
                "device_id": "fc_stub_1",
                "model": "FocusCalm",
                "rssi": -42,
                "serial": "FC-STUB-001",
            }
        ],
    }


@router.post("/connect")
def connect_focuscalm(
    request: DeviceConnectRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    device_id = f"fc_{uuid.uuid4().hex[:10]}"
    with _LOCK:
        _devices[device_id] = {
            "device_id": device_id,
            "user_id": user_id,
            "device_serial": request.device_serial or "FC-STUB-001",
            "connected_at": time.time(),
            "calibrated": False,
        }
    return {"connected": True, "device_id": device_id}


@router.post("/disconnect")
def disconnect_focuscalm(device_id: str | None = None) -> dict[str, Any]:
    with _LOCK:
        if device_id and device_id in _devices:
            del _devices[device_id]
            return {"disconnected": True, "device_id": device_id}
        if not device_id:
            removed = list(_devices.keys())
            _devices.clear()
            return {"disconnected": True, "removed_count": len(removed)}
    raise HTTPException(status_code=404, detail="Device not found")


@router.post("/calibrate")
def calibrate_focuscalm(
    request: CalibrateRequest,
    device_id: str | None = None,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    with _LOCK:
        if device_id and device_id not in _devices:
            raise HTTPException(status_code=404, detail="Device not found")
        cal_id = f"cal_{uuid.uuid4().hex[:10]}"
        _calibrations[cal_id] = {
            "calibration_id": cal_id,
            "user_id": user_id,
            "device_id": device_id or "fc_default",
            "duration_seconds": request.duration_seconds,
            "completed_at": time.time(),
            "baseline_focus": 0.55,
            "baseline_calm": 0.60,
        }
        if device_id and device_id in _devices:
            _devices[device_id]["calibrated"] = True
    return _calibrations[cal_id]


@router.post("/session/start")
def start_focuscalm_session(
    request: FocusCalmSessionRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    with _LOCK:
        if request.device_id not in _devices:
            raise HTTPException(status_code=404, detail="Device not found")
        session_id = f"fcs_{uuid.uuid4().hex[:10]}"
        _sessions[session_id] = {
            "session_id": session_id,
            "user_id": user_id,
            "device_id": request.device_id,
            "session_type": request.session_type,
            "started_at": time.time(),
            "stopped_at": None,
            "samples": 0,
        }
    return _sessions[session_id]


@router.post("/session/stop")
def stop_focuscalm_session(request: SessionStopRequest) -> dict[str, Any]:
    with _LOCK:
        session = _sessions.get(request.session_id)
        if not session:
            raise HTTPException(status_code=404, detail="Session not found")
        session["stopped_at"] = time.time()
        session["duration_seconds"] = session["stopped_at"] - session["started_at"]
    return session


@router.get("/metrics")
def get_focuscalm_metrics(session_id: str) -> dict[str, Any]:
    with _LOCK:
        session = _sessions.get(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    elapsed = (session.get("stopped_at") or time.time()) - session["started_at"]
    # Synthesised oscillation around the baseline so clients see plausible curves
    focus = 0.55 + 0.25 * math.sin(elapsed * 0.3)
    calm = 0.60 + 0.20 * math.cos(elapsed * 0.2)
    return {
        "session_id": session_id,
        "elapsed_seconds": round(elapsed, 2),
        "focus_score": round(focus, 3),
        "calm_score": round(calm, 3),
        "engagement": round((focus + calm) / 2.0, 3),
    }


@router.get("/device/{device_id}")
def get_focuscalm_device(device_id: str) -> dict[str, Any]:
    with _LOCK:
        device = _devices.get(device_id)
    if not device:
        raise HTTPException(status_code=404, detail="Device not found")
    return device
