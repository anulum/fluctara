# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for immersive experiences (spatial audio, noise, journeys)."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fluctara.immersive.engine import ImmersiveEngine

router = APIRouter(prefix="/api/v1/immersive", tags=["immersive"])

_engine: ImmersiveEngine | None = None


def _lazy() -> ImmersiveEngine:
    global _engine
    if _engine is None:
        _engine = ImmersiveEngine()
    return _engine


class NoiseRequest(BaseModel):
    color: str = "pink"
    duration_s: float = Field(10.0, gt=0, le=300)
    amplitude: float = Field(0.3, ge=0, le=1)


class SpatialRequest(BaseModel):
    azimuth: float = 0.0
    elevation: float = 0.0
    distance: float = 1.0


class SessionStartRequest(BaseModel):
    journey_id: str | None = None
    spatial: dict | None = None
    noise: dict | None = None


@router.post("/noise/generate")
def generate_noise(req: NoiseRequest):
    return _lazy().generate_noise(req.color, req.duration_s, req.amplitude)


@router.get("/noise/types")
def noise_types():
    return {"types": _lazy().get_noise_types()}


@router.post("/spatial/compute")
def compute_spatial(req: SpatialRequest):
    return _lazy().compute_spatial(req.azimuth, req.elevation, req.distance)


@router.get("/journeys")
def list_journeys():
    return {"journeys": _lazy().list_journeys()}


@router.get("/journeys/{journey_id}")
def get_journey(journey_id: str):
    j = _lazy().get_journey(journey_id)
    if not j:
        raise HTTPException(404, "Journey not found")
    return j


@router.post("/sessions/start")
def start_session(req: SessionStartRequest):
    s = _lazy().start_session(req.journey_id, req.spatial, req.noise)
    return asdict(s)


@router.post("/sessions/{session_id}/stop")
def stop_session(session_id: str):
    s = _lazy().stop_session(session_id)
    if not s:
        raise HTTPException(404, "Session not found")
    return asdict(s)


@router.get("/sessions")
def list_sessions(limit: int = 20):
    return {"sessions": _lazy().list_sessions(limit)}
