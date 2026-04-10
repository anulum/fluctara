# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Spatial Visual Compatibility (Phase 6C)
"""Standalone-compatible Phase 6C spatial visual scene routes.

These routes back the standalone /api/v3/spatial/* contract using FLUCTARA's
existing immersive engine substrate where possible, with a thin in-memory
scene cache for the standalone scene-id workflow.
"""

from __future__ import annotations

import uuid
from threading import RLock
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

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


class SpatialSceneRequest(BaseModel):
    scene_type: str = Field("immersive")
    frequency: float = Field(10.0, gt=0.0)
    geometry: str = Field("flower_of_life")
    color_palette: str = Field("ethereal")
    intensity: float = Field(0.6, ge=0.0, le=1.0)


class AnimationRequest(BaseModel):
    delta_time: float = Field(0.0, ge=0.0)


class GeometryRequest(BaseModel):
    geometry_type: str
    resolution: int = Field(64, ge=8, le=512)
    scale: float = Field(1.0, gt=0.0)


@router.get("/status")
def spatial_status() -> dict[str, Any]:
    return {
        "service": "Spatial Visual",
        "phase": 6,
        "available": True,
        "scene_count": len(_SCENES),
        "geometry_types": list(_GEOMETRY_TYPES),
        "palettes": list(_PALETTES.keys()),
    }


@router.post("/scene/create")
def create_spatial_scene(request: SpatialSceneRequest) -> dict[str, Any]:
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
    with _SCENES_LOCK:
        _SCENES[scene_id] = scene
    return scene


@router.get("/scene/{scene_id}")
def get_scene_data(scene_id: str) -> dict[str, Any]:
    with _SCENES_LOCK:
        scene = _SCENES.get(scene_id)
    if scene is None:
        raise HTTPException(status_code=404, detail="Scene not found")
    return scene


@router.post("/scene/{scene_id}/animate")
def animate_scene(scene_id: str, request: AnimationRequest) -> dict[str, Any]:
    with _SCENES_LOCK:
        scene = _SCENES.get(scene_id)
        if scene is None:
            raise HTTPException(status_code=404, detail="Scene not found")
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
    return {"types": list(_GEOMETRY_TYPES)}


@router.post("/geometry/generate")
def generate_geometry(request: GeometryRequest) -> dict[str, Any]:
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
    return {"palettes": [{"name": name, "colors": colors} for name, colors in _PALETTES.items()]}
