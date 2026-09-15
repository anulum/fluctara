# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — FocusCalm Compatibility (Phase 13)
"""Standalone-compatible /api/v1/focuscalm/* routes for the FocusCalm EEG headband.

The routes keep the standalone client's paths and request shapes. FocusCalm has no
published device protocol and no BrainFlow board (see the device catalogue), so nothing
can reach one: a scan finds nothing; connecting, calibrating and starting a session
answer 501 with the catalogue requirement; and a device or session id is always 404,
because none can exist. Earlier versions minted a stub device on every connect, returned
fixed calibration baselines and computed focus and calm scores from a sine of the elapsed
time; none of that was a measurement.

Every route sits behind the global authentication middleware. Nothing is stored, so no
account can reach another account's records.
"""

from __future__ import annotations

from typing import Any, NoReturn

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.provider_integration import catalogue_requirement, device_unavailable

router = APIRouter(prefix="/api/v1/focuscalm", tags=["focuscalm"])


class DeviceConnectRequest(BaseModel):
    """Serial of the headband to connect; the connection is refused."""

    device_serial: str | None = None


class CalibrateRequest(BaseModel):
    """Calibration length; calibration is refused."""

    duration_seconds: int = Field(60, ge=10, le=600)


class FocusCalmSessionRequest(BaseModel):
    """Device and session type for a session; the session is refused."""

    device_id: str
    session_type: str = Field("focus", pattern="^(focus|calm|both)$")


class SessionStopRequest(BaseModel):
    """Session to stop."""

    session_id: str


def _refuse(operation: str) -> NoReturn:
    """Raise the 501 refusal for a FocusCalm operation."""
    raise device_unavailable(DeviceType.FOCUSCALM, operation)


@router.post("/scan")
def scan_focuscalm_devices(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Report that no FocusCalm can be found, with what a scan would need."""
    return {
        "available": False,
        "devices": [],
        "integration": DEVICE_CATALOG[DeviceType.FOCUSCALM].integration.value,
        "requirement": catalogue_requirement(DeviceType.FOCUSCALM),
    }


@router.post("/connect")
def connect_focuscalm(
    request: DeviceConnectRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Refuse a connection with 501; the serial is not stored."""
    _refuse("Connecting a FocusCalm headband")


@router.post("/disconnect")
def disconnect_focuscalm(
    device_id: str | None = None,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Disconnect nothing: a named device is 404 and no device of the caller exists."""
    if device_id is not None:
        raise HTTPException(status_code=404, detail="Device not found")
    return {"disconnected": True, "removed_count": 0}


@router.post("/calibrate")
def calibrate_focuscalm(
    request: CalibrateRequest,
    device_id: str | None = None,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Refuse calibration with 501; no baseline is produced."""
    _refuse("Calibrating a FocusCalm headband")


@router.post("/session/start")
def start_focuscalm_session(
    request: FocusCalmSessionRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Refuse a session with 501; nothing would record it."""
    _refuse("Recording a FocusCalm session")


@router.post("/session/stop")
def stop_focuscalm_session(
    request: SessionStopRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Answer 404: no FocusCalm session can exist."""
    raise HTTPException(status_code=404, detail="Session not found")


@router.get("/metrics")
def get_focuscalm_metrics(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Answer 404: no FocusCalm session can exist, so there are no scores."""
    raise HTTPException(status_code=404, detail="Session not found")


@router.get("/device/{device_id}")
def get_focuscalm_device(
    device_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Answer 404: no FocusCalm device can exist."""
    raise HTTPException(status_code=404, detail="Device not found")
