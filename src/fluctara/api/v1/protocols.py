# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for clinical protocols (gamma, vagus, HRV, tinnitus)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fluctara.protocols.engine import (
    ClinicalProtocolEngine, GammaConfig, VagusConfig, HRVConfig, TinnitusConfig,
)

router = APIRouter(prefix="/api/v1/protocols", tags=["protocols"])

_engine: ClinicalProtocolEngine | None = None


def _lazy() -> ClinicalProtocolEngine:
    global _engine
    if _engine is None:
        _engine = ClinicalProtocolEngine()
    return _engine


class GammaRequest(BaseModel):
    duration_s: float = Field(30.0, gt=0)
    carrier_frequency: float = 250.0
    modulation_depth: float = 0.8
    include_binaural: bool = True


class VagusRequest(BaseModel):
    duration_s: float = Field(30.0, gt=0)
    mode: str = "ssp_inspired"
    intensity: float = 0.7


class HRVRequest(BaseModel):
    duration_s: float = Field(30.0, gt=0)
    breathing_rate: float = 6.0


class TinnitusRequest(BaseModel):
    duration_s: float = Field(30.0, gt=0)
    protocol: str = "notched_music"
    tinnitus_frequency: float = 4000.0
    notch_width: float = 500.0


class SessionStartRequest(BaseModel):
    protocol_type: str
    config: dict | None = None


@router.post("/gamma/generate")
def generate_gamma(req: GammaRequest):
    cfg = GammaConfig(carrier_frequency=req.carrier_frequency,
                      modulation_depth=req.modulation_depth,
                      include_binaural=req.include_binaural)
    return _lazy().generate_gamma(req.duration_s, cfg)


@router.post("/vagus/generate")
def generate_vagus(req: VagusRequest):
    from fluctara.protocols.engine import VagusMode
    cfg = VagusConfig(mode=VagusMode(req.mode), intensity=req.intensity)
    return _lazy().generate_vagus(req.duration_s, cfg)


@router.post("/hrv/generate")
def generate_hrv(req: HRVRequest):
    cfg = HRVConfig(breathing_rate=req.breathing_rate)
    return _lazy().generate_hrv_guide(req.duration_s, cfg)


@router.post("/tinnitus/generate")
def generate_tinnitus(req: TinnitusRequest):
    from fluctara.protocols.engine import TinnitusProtocol
    cfg = TinnitusConfig(protocol=TinnitusProtocol(req.protocol),
                         tinnitus_frequency=req.tinnitus_frequency,
                         notch_width=req.notch_width)
    return _lazy().generate_tinnitus(req.duration_s, cfg)


@router.get("/info/{protocol_type}")
def protocol_info(protocol_type: str):
    return _lazy().get_protocol_info(protocol_type)


@router.get("/types")
def list_protocol_types():
    return {"types": ["gamma", "vagus", "hrv", "tinnitus"]}


@router.post("/sessions/start")
def start_session(req: SessionStartRequest):
    from dataclasses import asdict
    s = _lazy().start_session(req.protocol_type, req.config)
    return asdict(s)


@router.post("/sessions/{session_id}/stop")
def stop_session(session_id: str):
    from dataclasses import asdict
    s = _lazy().stop_session(session_id)
    if not s:
        raise HTTPException(404, "Session not found")
    return asdict(s)


@router.get("/sessions")
def list_sessions(limit: int = 20):
    from dataclasses import asdict
    return {"sessions": [asdict(s) for s in _lazy().list_sessions(limit)]}
