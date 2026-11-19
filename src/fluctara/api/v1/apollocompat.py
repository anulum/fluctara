# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Apollo Neuro Compatibility (Phase 13)
"""Standalone-compatible /api/v1/apollo/* routes for the Apollo Neuro vibrotactile wearable.

The routes keep the standalone client's paths and request shapes. Apollo Neuro has no
published device protocol (see the device catalogue), so nothing can reach one: a scan
finds nothing; connecting and starting a vibe answer 501 with the catalogue requirement;
and a device or session id is always 404, because none can exist. Earlier versions
returned a stub device with a made-up Bluetooth address and ran vibe sessions with no
device behind them. The vibe list and the recommendation table are fixed reference data.

Every route sits behind the global authentication middleware. Nothing is stored, so no
account can reach another account's records.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.provider_integration import catalogue_requirement, device_unavailable

router = APIRouter(prefix="/api/v1/apollo", tags=["apollo"])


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

_RECOMMENDATION_BASIS = (
    "Fixed table keyed by state and time of day; hrv and stress are not used, and an "
    "unlisted combination falls back to clear_focused."
)


class DeviceConnectRequest(BaseModel):
    """Bluetooth address of the wearable to connect; the connection is refused."""

    device_address: str | None = None


class ApolloVibeRequest(BaseModel):
    """Vibe, intensity and duration for a session; the session is refused."""

    vibe: str
    intensity: float = Field(0.5, ge=0.0, le=1.0)
    duration_minutes: int = Field(15, ge=1, le=120)


class SessionStopRequest(BaseModel):
    """Session to stop."""

    session_id: str


class ApolloIntensityRequest(BaseModel):
    """New intensity for a session."""

    session_id: str
    intensity: float = Field(..., ge=0.0, le=1.0)


@router.post("/scan")
def scan_apollo_devices(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Report that no Apollo Neuro can be found, with what a scan would need."""
    return {
        "devices": [],
        "count": 0,
        "integration": DEVICE_CATALOG[DeviceType.APOLLO_NEURO].integration.value,
        "requirement": catalogue_requirement(DeviceType.APOLLO_NEURO),
    }


@router.post("/connect")
def connect_apollo(
    request: DeviceConnectRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Refuse a connection with 501; the address is not stored."""
    raise device_unavailable(DeviceType.APOLLO_NEURO, "Connecting an Apollo Neuro wearable")


@router.post("/disconnect")
def disconnect_apollo(
    device_id: str | None = None,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Disconnect nothing: a named device is 404 and no device of the caller exists."""
    if device_id:
        raise HTTPException(status_code=404, detail="Device not found")
    return {"disconnected": True, "removed_count": 0}


@router.get("/vibes")
def get_apollo_vibes(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """List the fixed vibe reference entries."""
    return {"vibes": [{"id": vid, **payload} for vid, payload in _VIBES.items()]}


@router.post("/vibe/start")
def start_apollo_vibe(
    request: ApolloVibeRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Refuse a vibe session with 501; an unknown vibe is 400."""
    if request.vibe not in _VIBES:
        raise HTTPException(status_code=400, detail=f"Unknown vibe: {request.vibe}")
    raise device_unavailable(DeviceType.APOLLO_NEURO, "Delivering an Apollo Neuro vibe")


@router.post("/vibe/stop")
def stop_apollo_vibe(
    request: SessionStopRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Answer 404: no Apollo Neuro session can exist."""
    raise HTTPException(status_code=404, detail="Session not found")


@router.post("/intensity")
def adjust_apollo_intensity(
    request: ApolloIntensityRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Answer 404: no Apollo Neuro session can exist."""
    raise HTTPException(status_code=404, detail="Session not found")


@router.get("/session/{session_id}")
def get_apollo_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Answer 404: no Apollo Neuro session can exist."""
    raise HTTPException(status_code=404, detail="Session not found")


@router.get("/recommend")
def get_apollo_recommendation(
    state: str = Query(..., description="Current state: stressed, tired, unfocused, anxious"),
    time_of_day: str = Query(..., description="Time: morning, afternoon, evening, night"),
    hrv: float | None = None,
    stress: float | None = None,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Look up a vibe in the fixed recommendation table and say how it was chosen.

    A supplied HRV value is biometric and needs the biometric choice.
    """
    if hrv is not None:
        require_biometric_choice(user_id)
    vibe_id = _RECOMMENDATIONS.get((state, time_of_day), "clear_focused")
    vibe = _VIBES[vibe_id]
    return {
        "recommended_vibe": vibe_id,
        "vibe_details": vibe,
        "context": {"state": state, "time_of_day": time_of_day, "hrv": hrv, "stress": stress},
        "basis": _RECOMMENDATION_BASIS,
    }
