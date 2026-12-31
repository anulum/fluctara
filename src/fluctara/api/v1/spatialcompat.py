# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Spatial Visual Compatibility
"""Standalone-compatible spatial visual scene routes.

These routes back the standalone /api/v3/spatial/* contract using FLUCTARA's
existing immersive suite substrate where possible, with a thin in-memory
scene cache for the standalone scene-id workflow.

Authorisation (lead first)
--------------------------
Every ``/api/v3/spatial/*`` route sits behind the global authentication
middleware, so ``request.state.user_id`` is always populated. A **scene is a
per-caller resource**: the account that creates it owns it, recorded in the
module-level ``_scene_owner`` side map (kept off the scene record so the wire
shape — which the standalone contract fixes — is unchanged). Only the owner may
read a scene or advance its animation; a scene the caller does not own — like
one that does not exist — returns an indistinguishable 404. The scene holds only
client-supplied rendering parameters (geometry, palette, animation frame), not
sensitive data, so the exposure is limited to cross-caller config disclosure and
frame-counter tampering — but the ownership boundary is enforced regardless.
``/geometry`` and ``/palettes`` and ``/status`` are static reference / aggregate
data.
"""

from __future__ import annotations

import uuid
from threading import RLock
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.retention import checked, owners_of
from fluctara.api.v1.deps import get_current_user_id

router = APIRouter(prefix="/api/v3/spatial", tags=["spatial"])

_GEOMETRY_TYPES = (
    "flower_of_life",
    "metatron_cube",
    "merkaba",
    "torus",
    "thirteen_fold",
    "sri_yantra",
    "fibonacci_spiral",
)

_PALETTES: dict[str, list[str]] = {
    "ethereal": ["#7c5cff", "#a78bfa", "#c4b5fd", "#e9e4ff"],
    "solar": ["#ff6b35", "#ffa44a", "#ffd166", "#fff5d4"],
    "lunar": ["#1e293b", "#334155", "#94a3b8", "#e2e8f0"],
    "forest": ["#064e3b", "#10b981", "#6ee7b7", "#d1fae5"],
    "cosmic": ["#0f0c29", "#302b63", "#24243e", "#7c5cff"],
}

_SCENES_LOCK = RLock()
_SCENES: dict[str, dict[str, Any]] = {}
# scene_id -> owning account (request.state.user_id). Held beside the cache so
# the serialised scene record stays wire-identical to the standalone contract.
_scene_owner = owners_of(_SCENES)


def _owned_scene(scene_id: str, owner: str) -> dict[str, Any]:
    """Return the caller's scene or raise an indistinguishable 404.

    A missing scene and another caller's scene yield the same 404, so the
    surface never confirms the existence of a scene the caller does not own.
    Must be called with ``_SCENES_LOCK`` held.
    """
    scene = _SCENES.get(scene_id)
    if scene is None or _scene_owner.get(scene_id) != owner:
        raise HTTPException(status_code=404, detail="Scene not found")
    return scene


class SpatialSceneRequest(BaseModel):
    """Parameters for creating a caller-owned spatial visual scene."""

    model_config = ConfigDict(allow_inf_nan=False)
    scene_type: str = Field("immersive")
    frequency: float = Field(10.0, gt=0.0)
    geometry: str = Field("flower_of_life")
    color_palette: str = Field("ethereal")
    intensity: float = Field(0.6, ge=0.0, le=1.0)


class AnimationRequest(BaseModel):
    """Frame-advance time step in seconds for an owned spatial scene."""

    model_config = ConfigDict(allow_inf_nan=False)
    delta_time: float = Field(0.0, ge=0.0)


class GeometryRequest(BaseModel):
    """Parameters for calculating sacred-geometry mesh resolution metadata."""

    model_config = ConfigDict(allow_inf_nan=False)
    geometry_type: str
    resolution: int = Field(64, ge=8, le=512)
    scale: float = Field(1.0, gt=0.0)


@router.get("/status")
def spatial_status() -> dict[str, Any]:
    """Report what the scene catalogue offers.

    The answer used to carry ``scene_count``, the number of scenes every account held,
    which told a caller nothing it needed and something about everyone else. The geometry
    types and palettes are catalogue data a client does need.
    """
    return {
        "service": "Spatial Visual",
        "available": True,
        "geometry_types": list(_GEOMETRY_TYPES),
        "palettes": list(_PALETTES.keys()),
    }


@router.post("/scene/create")
def create_spatial_scene(
    request: SpatialSceneRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Validate geometry and palette, then store a caller-owned spatial scene."""
    if request.geometry not in _GEOMETRY_TYPES:
        raise HTTPException(status_code=400, detail=f"Unknown geometry: {request.geometry}")
    if request.color_palette not in _PALETTES:
        raise HTTPException(status_code=400, detail=f"Unknown palette: {request.color_palette}")
    scene_id = f"scn_{uuid.uuid4().hex[:12]}"
    scene = {
        "scene_id": scene_id,
        "scene_type": request.scene_type,
        "frequency": request.frequency,
        "geometry": request.geometry,
        "color_palette": request.color_palette,
        "intensity": request.intensity,
        "frame": 0,
        "elapsed_seconds": 0.0,
    }
    checked(scene)
    with _SCENES_LOCK:
        _SCENES[scene_id] = scene
        _scene_owner[scene_id] = user_id
    return scene


@router.get("/scene/{scene_id}")
def get_scene_data(
    scene_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the caller's spatial scene state, or raise 404 if absent or unowned."""
    with _SCENES_LOCK:
        return _owned_scene(scene_id, user_id)


@router.post("/scene/{scene_id}/animate")
def animate_scene(
    scene_id: str,
    request: AnimationRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Advance the frame counter and elapsed time on the caller's spatial scene."""
    with _SCENES_LOCK:
        scene = _owned_scene(scene_id, user_id)
        scene["frame"] = int(scene["frame"]) + 1
        scene["elapsed_seconds"] = float(scene["elapsed_seconds"]) + request.delta_time
        return {
            "scene_id": scene_id,
            "frame": scene["frame"],
            "elapsed_seconds": scene["elapsed_seconds"],
            "delta_time": request.delta_time,
        }


@router.get("/geometry/types")
def list_geometry_types() -> dict[str, Any]:
    """Return the supported sacred-geometry identifiers."""
    return {"types": list(_GEOMETRY_TYPES)}


@router.post("/geometry/generate")
def generate_geometry(request: GeometryRequest) -> dict[str, Any]:
    """Return deterministic vertex-count metadata for a valid geometry request."""
    if request.geometry_type not in _GEOMETRY_TYPES:
        raise HTTPException(
            status_code=400, detail=f"Unknown geometry_type: {request.geometry_type}"
        )
    return {
        "geometry_type": request.geometry_type,
        "resolution": request.resolution,
        "scale": request.scale,
        "vertex_count": request.resolution * request.resolution,
    }


@router.get("/palettes")
def list_palettes() -> dict[str, Any]:
    """Return the named colour palettes available for spatial scenes."""
    return {"palettes": [{"name": name, "colors": colors} for name, colors in _PALETTES.items()]}


def erase_user_data(user_id: str) -> int:
    """Erase all process-memory spatial visual scenes owned by ``user_id``."""
    removed = 0
    with _SCENES_LOCK:
        owned = _scene_owner.keys_for(user_id)
        for sid in owned:
            del _scene_owner[sid]
            del _SCENES[sid]
            removed += 1
    return removed
