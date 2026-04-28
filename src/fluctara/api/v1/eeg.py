# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — EEG Compatibility
"""EEG compatibility routes exposed under a logical module name."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from fluctara.api.v1.phase6a import EEGConnectRequest, EEGSessionStartRequest, _get_eeg_service

router = APIRouter(prefix="/api/v2/eeg", tags=["EEG Integration"])


@router.get("/devices")
def list_eeg_devices() -> dict[str, Any]:
    service = _get_eeg_service()
    return {
        "devices": service.get_available_devices(),
        "connected": service.is_connected(),
        "recording": service.is_recording(),
    }


@router.get("/bands")
def get_brainwave_bands() -> dict[str, Any]:
    return {"bands": _get_eeg_service().get_brainwave_bands()}


@router.post("/connect")
def connect_eeg_device(request: EEGConnectRequest) -> dict[str, Any]:
    if not _get_eeg_service().connect_device(request.device_type, request.port):
        raise HTTPException(status_code=400, detail=f"Invalid device type: {request.device_type}")
    return {
        "success": True,
        "device_type": request.device_type,
        "message": f"Connected to {request.device_type}",
    }


@router.post("/disconnect")
def disconnect_eeg_device() -> dict[str, Any]:
    _get_eeg_service().disconnect_device()
    return {"success": True, "message": "Device disconnected"}


@router.post("/session/start")
def start_eeg_session(request: EEGSessionStartRequest) -> dict[str, Any]:
    service = _get_eeg_service()
    if not service.is_connected():
        raise HTTPException(status_code=400, detail="No device connected")
    session_id = service.start_session(request.target_frequency, request.metadata)
    if session_id is None:
        raise HTTPException(status_code=500, detail="Failed to start session")
    return {
        "success": True,
        "session_id": session_id,
        "target_frequency": request.target_frequency,
    }


@router.post("/session/stop")
def stop_eeg_session() -> dict[str, Any]:
    session_data = _get_eeg_service().stop_session()
    if session_data is None:
        raise HTTPException(status_code=400, detail="No active session")
    return {
        "success": True,
        "session_id": session_data["session_id"],
        "duration_seconds": session_data["duration_seconds"],
        "average_entrainment": session_data["average_entrainment"],
        "entrainment_percentage": session_data["entrainment_percentage"],
    }


@router.get("/session/state")
def get_eeg_state() -> dict[str, Any]:
    state = _get_eeg_service().get_current_state()
    if state is None:
        return {"recording": False, "state": None}
    return {"recording": True, "state": state}


@router.get("/session/summary")
def get_eeg_session_summary() -> dict[str, Any]:
    summary = _get_eeg_service().get_session_summary()
    if summary is None:
        return {"active_session": False, "summary": None}
    return {"active_session": bool(summary["is_active"]), "summary": summary}
