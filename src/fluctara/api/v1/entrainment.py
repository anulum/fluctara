# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""FastAPI routes for the entrainment protocol engine."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v1/entrainment", tags=["entrainment"])

_engine = None


def _lazy_engine(protocol_id: str = "instant_calm"):
    global _engine
    if _engine is not None and _engine.protocol_id == protocol_id:
        return _engine
    try:
        from fluctara.entrainment.engine import EntrainmentEngine

        _engine = EntrainmentEngine(protocol_id)
    except RuntimeError:
        return None
    return _engine


class StartRequest(BaseModel):
    protocol_id: str = Field("instant_calm")


class TickRequest(BaseModel):
    dt_s: float = Field(..., gt=0.0, le=3600.0)


class ClassifyRequest(BaseModel):
    hz: float = Field(..., ge=0.0, le=200.0)


@router.get("/protocols")
def list_protocols():
    try:
        from fluctara.entrainment.engine import list_protocols as _lp

        return {"protocols": _lp()}
    except RuntimeError:
        raise HTTPException(503, "Rust engine not available") from None


@router.get("/bands")
def brainwave_bands():
    try:
        from fluctara.entrainment.engine import brainwave_bands as _bb

        return {"bands": _bb()}
    except RuntimeError:
        raise HTTPException(503, "Rust engine not available") from None


@router.post("/classify")
def classify_frequency(req: ClassifyRequest):
    try:
        from fluctara.entrainment.engine import classify_frequency as _cf

        band = _cf(req.hz)
        return {"hz": req.hz, "band": band}
    except RuntimeError:
        raise HTTPException(503, "Rust engine not available") from None


@router.post("/start")
def start_session(req: StartRequest):
    try:
        eng = _lazy_engine(req.protocol_id)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(400, str(exc)) from None
    if eng is None:
        raise HTTPException(503, "Rust engine not available") from None
    eng.start()
    return {
        "state": eng.state,
        "protocol_id": eng.protocol_id,
        "name": eng.name,
        "category": eng.category,
        "phases": eng.phase_count,
        "duration_s": eng.duration_s,
    }


@router.post("/tick")
def tick_session(req: TickRequest):
    eng = _lazy_engine()
    if eng is None:
        raise HTTPException(503, "Rust engine not available") from None
    eng.tick(req.dt_s)
    return {"state": eng.state, "progress": eng.progress}


@router.get("/snapshot")
def get_snapshot():
    eng = _lazy_engine()
    if eng is None:
        raise HTTPException(503, "Rust engine not available") from None
    snap = eng.snapshot()
    if snap is None:
        return {"state": eng.state, "snapshot": None}
    return {"state": eng.state, "snapshot": snap}


@router.get("/target")
def current_target():
    eng = _lazy_engine()
    if eng is None:
        raise HTTPException(503, "Rust engine not available") from None
    target = eng.current_target()
    return {"state": eng.state, "target": target}


@router.post("/pause")
def pause_session():
    eng = _lazy_engine()
    if eng is None:
        raise HTTPException(503, "Rust engine not available") from None
    eng.pause()
    return {"state": eng.state}


@router.post("/resume")
def resume_session():
    eng = _lazy_engine()
    if eng is None:
        raise HTTPException(503, "Rust engine not available") from None
    eng.resume()
    return {"state": eng.state}


@router.post("/stop")
def stop_session():
    eng = _lazy_engine()
    if eng is None:
        raise HTTPException(503, "Rust engine not available") from None
    eng.stop()
    return {"state": eng.state}
