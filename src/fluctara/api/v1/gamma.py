# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Gamma Compatibility
"""Gamma compatibility routes exposed under a logical module name."""

from __future__ import annotations

import math
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.gamma_compat import GammaSessionStartRequest, _get_gamma_service

router = APIRouter(prefix="/api/v2/gamma", tags=["40Hz Gamma Protocol"])


@router.get("/presets")
def list_gamma_presets() -> dict[str, Any]:
    """Return the available 40 Hz gamma entrainment presets."""
    return {"presets": _get_gamma_service().get_presets()}


@router.get("/presets/{preset_id}")
def get_gamma_preset(preset_id: str) -> dict[str, Any]:
    """Return the configuration dictionary for a single gamma preset."""
    config = _get_gamma_service().get_preset_config(preset_id)
    if config is None:
        raise HTTPException(status_code=404, detail=f"Preset not found: {preset_id}")
    return {"preset_id": preset_id, "config": config}


@router.get("/modalities")
def list_gamma_modalities() -> dict[str, Any]:
    """Return the supported sensory modalities for gamma entrainment."""
    return {"modalities": _get_gamma_service().get_modalities()}


@router.get("/audio-methods")
def list_audio_methods() -> dict[str, Any]:
    """Return the supported acoustic modulation methods for gamma sessions."""
    return {"methods": _get_gamma_service().get_audio_methods()}


@router.get("/visual-patterns")
def list_visual_patterns() -> dict[str, Any]:
    """Return the supported visual flicker patterns for gamma sessions."""
    return {"patterns": _get_gamma_service().get_visual_patterns()}


@router.post("/safety-check")
def check_gamma_safety(
    preset_id: str | None = Body(default=None),
    custom_config: dict[str, Any] | None = Body(default=None),
    user_conditions: list[str] = Body(default_factory=list),
) -> dict[str, Any]:
    """Screen a gamma preset or custom configuration against user contraindications."""
    return _get_gamma_service().check_safety(preset_id, custom_config, user_conditions)


@router.get("/contraindications")
def get_contraindications() -> list[str]:
    """Return the list of clinical contraindications for gamma stimulation."""
    return _get_gamma_service().get_contraindication_list()


@router.post("/session/start")
def start_gamma_session(
    request: GammaSessionStartRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Start a gamma stimulation session for the authenticated user."""
    result = _get_gamma_service(user_id).start_session(
        request.preset_id,
        request.custom_config,
        request.user_conditions,
    )
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("error", "Failed to start session"))
    return result


@router.get("/session/state")
def get_gamma_session_state(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return the active gamma session state for the authenticated user."""
    state = _get_gamma_service(user_id).get_current_state()
    if state is None:
        return {"active_session": False, "state": None}
    return {"active_session": True, "state": state}


@router.post("/session/update")
def update_gamma_session(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Advance and return the active gamma session state."""
    state = _get_gamma_service(user_id).update_session()
    if state is None:
        return {"active_session": False}
    return {"active_session": True, "state": state}


@router.post("/session/pause")
def pause_gamma_session(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Pause the authenticated user's active gamma session."""
    return _get_gamma_service(user_id).pause_session()


@router.post("/session/resume")
def resume_gamma_session(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Resume the authenticated user's paused gamma session."""
    return _get_gamma_service(user_id).resume_session()


@router.post("/session/stop")
def stop_gamma_session(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Stop the authenticated user's active gamma session."""
    return _get_gamma_service(user_id).stop_session()


@router.get("/session/visual-frame")
def get_visual_frame(
    timestamp: float | None = None,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the visual flicker frame at ``timestamp`` for the active gamma session."""
    if timestamp is not None and not math.isfinite(timestamp):
        raise HTTPException(status_code=400, detail="timestamp must be finite")
    frame = _get_gamma_service(user_id).get_visual_frame(timestamp)
    if frame is None:
        return {"active": False, "frame": None}
    return {"active": True, "frame": frame}


@router.get("/session/audio-params")
def get_audio_params(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return the current audio synthesis parameters for the active gamma session."""
    params = _get_gamma_service(user_id).get_audio_parameters()
    if params is None:
        return {"active": False, "params": None}
    return {"active": True, "params": params}


@router.get("/history")
def get_gamma_history(
    limit: int = Query(default=10, ge=1, le=100),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return recent gamma session records for the authenticated user."""
    return {"sessions": _get_gamma_service(user_id).get_session_history(limit)}
