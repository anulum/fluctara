# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""FastAPI routes for biometric signal processing and closed-loop control."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v1/biometrics", tags=["biometrics"])

_bio_engine = None
_loop_engine = None


def _lazy_bio() -> Any:
    global _bio_engine
    if _bio_engine is None:
        try:
            from fluctara.biometrics.engine import BiometricsEngine

            _bio_engine = BiometricsEngine()
        except RuntimeError:
            return None
    return _bio_engine


def _lazy_loop() -> Any:
    global _loop_engine
    if _loop_engine is None:
        try:
            from fluctara.biometrics.engine import ClosedLoopEngine

            _loop_engine = ClosedLoopEngine()
        except RuntimeError:
            return None
    return _loop_engine


class RRIntervalRequest(BaseModel):
    rr_ms: float = Field(..., ge=200.0, le=2500.0)


class EEGSignalRequest(BaseModel):
    signal: list[float] = Field(..., min_length=64, max_length=65536)


class CoherenceRequest(BaseModel):
    hrv_signal: list[float] = Field(..., min_length=4)
    eeg_signal: list[float] = Field(..., min_length=4)


class AdaptationRequest(BaseModel):
    metrics: list[float] = Field(..., min_length=1, max_length=16)
    time_s: float = Field(0.0, ge=0.0)


@router.post("/hrv/add")
def add_rr_interval(req: RRIntervalRequest) -> Any:
    eng = _lazy_bio()
    if eng is None:
        raise HTTPException(503, "Rust engine not available")
    eng.add_rr_interval(req.rr_ms)
    return {"buffer_len": eng.hrv_buffer_len()}


@router.get("/hrv/analyze")
def analyze_hrv() -> Any:
    eng = _lazy_bio()
    if eng is None:
        raise HTTPException(503, "Rust engine not available")
    result: dict[str, Any] | None = eng.analyze_hrv()
    if result is None:
        return {"status": "insufficient_data", "buffer_len": eng.hrv_buffer_len()}
    return result


@router.post("/eeg/band_powers")
def eeg_band_powers(req: EEGSignalRequest) -> Any:
    eng = _lazy_bio()
    if eng is None:
        raise HTTPException(503, "Rust engine not available")
    result: dict[str, Any] = eng.eeg_band_powers(req.signal)
    return result


@router.post("/eeg/peak_frequency")
def eeg_peak_frequency(req: EEGSignalRequest) -> Any:
    eng = _lazy_bio()
    if eng is None:
        raise HTTPException(503, "Rust engine not available")
    freq = eng.eeg_peak_frequency(req.signal)
    return {"peak_hz": freq}


@router.post("/eeg/artifact_check")
def eeg_artifact_check(req: EEGSignalRequest) -> Any:
    eng = _lazy_bio()
    if eng is None:
        raise HTTPException(503, "Rust engine not available")
    return {"has_artifact": eng.eeg_has_artifact(req.signal)}


@router.post("/coherence")
def coherence_index(req: CoherenceRequest) -> Any:
    eng = _lazy_bio()
    if eng is None:
        raise HTTPException(503, "Rust engine not available")
    idx = eng.coherence_index(req.hrv_signal, req.eeg_signal)
    return {"coherence_index": idx}


@router.get("/loop/state")
def loop_state() -> Any:
    eng = _lazy_loop()
    if eng is None:
        raise HTTPException(503, "Rust engine not available")
    return {"state": eng.session_state}


@router.post("/loop/start")
def loop_start() -> Any:
    eng = _lazy_loop()
    if eng is None:
        raise HTTPException(503, "Rust engine not available")
    eng.start()
    return {"state": eng.session_state}


@router.post("/loop/stop")
def loop_stop() -> Any:
    eng = _lazy_loop()
    if eng is None:
        raise HTTPException(503, "Rust engine not available")
    eng.stop()
    return {"state": eng.session_state}


@router.post("/loop/adapt")
def loop_adapt(req: AdaptationRequest) -> Any:
    eng = _lazy_loop()
    if eng is None:
        raise HTTPException(503, "Rust engine not available")
    outcomes = eng.evaluate_rules(req.metrics, req.time_s)
    return {"outcomes": outcomes}
