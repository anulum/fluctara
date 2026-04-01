# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# Fluctara — WebXR API

from __future__ import annotations
from typing import Any
from fastapi import APIRouter
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v1/webxr", tags=["webxr"])

class XRMappingRequest(BaseModel):
    radius: float = Field(2.0, ge=0.5, le=10.0)
    pattern: str = "metatron"

@router.post("/mapping")
async def get_xr_mapping(req: XRMappingRequest) -> Any:
    """Get 3D spatial mapping for immersive geometry."""
    try:
        from fluctara_engine import py_map_metatron_xr
        nodes = py_map_metatron_xr(req.radius)
        return {"pattern": req.pattern, "nodes": nodes}
    except ImportError:
        return {"error": "Rust engine not available"}

@router.get("/status")
async def get_xr_status() -> Any:
    return {"webxr_supported": True, "spatial_audio": "HRTF"}
