# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for immersive experiences (spatial audio, noise, journeys)."""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.db.deps import Session, get_db

if TYPE_CHECKING:
    from fluctara.immersive.engine import ImmersiveEngine
    from fluctara.immersive.orm_engine import ORMImmersiveEngine

router = APIRouter(prefix="/api/v1/immersive", tags=["immersive"])


_inmem: ImmersiveEngine | None = None


def _get_inmem() -> ImmersiveEngine:
    global _inmem
    if _inmem is None:
        from fluctara.immersive.engine import ImmersiveEngine

        _inmem = ImmersiveEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMImmersiveEngine:
    from fluctara.immersive.orm_engine import ORMImmersiveEngine

    return ORMImmersiveEngine(db=db)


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
    spatial: dict[str, Any] | None = None
    noise: dict[str, Any] | None = None


@router.post("/noise/generate")
def generate_noise(req: NoiseRequest) -> Any:
    return _get_inmem().generate_noise(req.color, req.duration_s, req.amplitude)


@router.get("/noise/types")
def noise_types() -> Any:
    return {"types": _get_inmem().get_noise_types()}


@router.post("/spatial/compute")
def compute_spatial(req: SpatialRequest) -> Any:
    return _get_inmem().compute_spatial(req.azimuth, req.elevation, req.distance)


@router.get("/journeys")
def list_journeys() -> Any:
    return {"journeys": _get_inmem().list_journeys()}


@router.get("/journeys/{journey_id}")
def get_journey(journey_id: str) -> Any:
    j = _get_inmem().get_journey(journey_id)
    if not j:
        raise HTTPException(404, "Journey not found")
    return j


@router.post("/sessions/start")
def start_session(req: SessionStartRequest) -> Any:
    s = _get_inmem().start_session(req.journey_id, req.spatial, req.noise)
    return asdict(s)


@router.post("/sessions/{session_id}/stop")
def stop_session(session_id: str) -> Any:
    s = _get_inmem().stop_session(session_id)
    if not s:
        raise HTTPException(404, "Session not found")
    return asdict(s)


@router.get("/sessions")
def list_sessions(limit: int = 20) -> Any:
    return {"sessions": _get_inmem().list_sessions(limit)}
