# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Somatic API
"""REST endpoints for somatic (full-body haptic) routing.

Authorisation (lead first)
--------------------------
Every route runs behind the global ``AuthMiddleware`` (anonymous ⇒ 401). The
surface holds no per-user state, so there is no ownership model and no IDOR to
bypass. The haptic compute is delegated to the Rust ``RustSomaticEngine``; there
is no Python fallback, so when the compiled ``fluctara_engine`` extension is
unavailable the ``pattern`` / ``mapping`` routes degrade to an explicit
``{"error": ...}`` body rather than crash.

Request validation rejects an unknown ``pattern`` and an empty ``frequencies``
list with a 422 **before** the FFI boundary, so neither can reach the engine as
an unhandled ``PyValueError`` (a 500) or an ``i % 0`` panic in ``map_to_nodes``.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter(prefix="/api/v1/somatic", tags=["somatic"])


class HapticPatternRequest(BaseModel):
    """Parameters for a haptic control-signal render.

    ``pattern`` is constrained to the four waveforms the engine understands so an
    unknown value is a 422 rather than a 500 from the Rust ``PyValueError``.
    """

    pattern: Literal["sine", "pulse", "wave", "impulse"] = "sine"
    frequency_hz: float = Field(10.0, ge=0.1, le=1000.0)
    intensity: float = Field(0.5, ge=0.0, le=1.0)
    duration_s: float = Field(5.0, ge=0.1, le=60.0)


class NodeMappingRequest(BaseModel):
    """Frequencies to route onto the somatic node layout.

    At least one frequency is required; an empty list would divide by zero in the
    engine's node mapping, so it is rejected as a 422 here.
    """

    model_config = ConfigDict(allow_inf_nan=False)
    frequencies: list[float] = Field(..., min_length=1, max_length=1024)


@router.post("/pattern")
async def generate_haptic_pattern(req: HapticPatternRequest) -> Any:
    """Render a haptic control signal, reporting its sample count and rate."""
    try:
        from fluctara_engine import RustSomaticEngine
    except ImportError:
        return {"error": "Rust engine not available"}
    engine = RustSomaticEngine(44100)
    signal = engine.generate_pattern(req.pattern, req.frequency_hz, req.intensity, req.duration_s)
    return {"pattern": req.pattern, "signal_length": len(signal), "sample_rate": 44100}


@router.post("/mapping")
async def get_node_mapping(req: NodeMappingRequest) -> Any:
    """Map each requested frequency onto the somatic haptic node layout."""
    try:
        from fluctara_engine import RustSomaticEngine
    except ImportError:
        return {"error": "Rust engine not available"}
    engine = RustSomaticEngine(44100)
    nodes = engine.map_to_nodes(req.frequencies)
    return {"nodes": nodes}


@router.get("/status")
async def get_somatic_status() -> Any:
    """Report the supported haptic devices and the channel count."""
    return {"supported_devices": ["bHaptics", "Tactot", "Apollo Neuro", "Lief"], "channels": 20}
