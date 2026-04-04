# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Somatic API

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v1/somatic", tags=["somatic"])


class HapticPatternRequest(BaseModel):
    pattern: str = "sine"
    frequency_hz: float = Field(10.0, ge=0.1, le=1000.0)
    intensity: float = Field(0.5, ge=0.0, le=1.0)
    duration_s: float = Field(5.0, ge=0.1, le=60.0)


class NodeMappingRequest(BaseModel):
    frequencies: list[float]


@router.post("/pattern")
async def generate_haptic_pattern(req: HapticPatternRequest) -> Any:
    """Generate a haptic control signal."""
    try:
        from fluctara_engine import RustSomaticEngine

        engine = RustSomaticEngine(44100)
        signal = engine.generate_pattern(
            req.pattern, req.frequency_hz, req.intensity, req.duration_s
        )
        return {"pattern": req.pattern, "signal_length": len(signal), "sample_rate": 44100}
    except ImportError:
        return {"error": "Rust engine not available"}


@router.post("/mapping")
async def get_node_mapping(req: NodeMappingRequest) -> Any:
    """Get mapping of frequencies to somatic nodes."""
    try:
        from fluctara_engine import RustSomaticEngine

        engine = RustSomaticEngine(44100)
        nodes = engine.map_to_nodes(req.frequencies)
        return {"nodes": nodes}
    except ImportError:
        return {"error": "Rust engine not available"}


@router.get("/status")
async def get_somatic_status() -> Any:
    return {"supported_devices": ["bHaptics", "Tactot", "Apollo Neuro", "Lief"], "channels": 20}
