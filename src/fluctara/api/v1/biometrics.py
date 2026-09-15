# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Biometrics
"""FastAPI routes for biometric signal processing and closed-loop control."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter(prefix="/api/v1/biometrics", tags=["biometrics"])

_bio_engine = None
_loop_engine = None


def _lazy_bio() -> Any:
    global _bio_engine
    if _bio_engine is None:
        try:
            from fluctara.biometrics.processing import BiometricsAnalyzer

            _bio_engine = BiometricsAnalyzer()
        except RuntimeError:
            return None
    return _bio_engine


def _lazy_loop() -> Any:
    global _loop_engine
    if _loop_engine is None:
        try:
            from fluctara.biometrics.processing import ClosedLoopController

            _loop_engine = ClosedLoopController()
        except RuntimeError:
            return None
    return _loop_engine


class RRIntervalRequest(BaseModel):
    """One R-R interval in milliseconds, 200–2500."""

    rr_ms: float = Field(..., ge=200.0, le=2500.0)


class EEGSignalRequest(BaseModel):
    """A single-channel EEG segment of 64 to 65 536 finite samples."""

    model_config = ConfigDict(allow_inf_nan=False)
    signal: list[float] = Field(..., min_length=64, max_length=65536)


class CoherenceRequest(BaseModel):
    """An HRV series and an EEG series, at least four finite values each."""

    model_config = ConfigDict(allow_inf_nan=False)
    hrv_signal: list[float] = Field(..., min_length=4)
    eeg_signal: list[float] = Field(..., min_length=4)


class AdaptationRequest(BaseModel):
    """Up to 16 finite metric values and the session time they were observed at."""

    model_config = ConfigDict(allow_inf_nan=False)
    metrics: list[float] = Field(..., min_length=1, max_length=16)
    time_s: float = Field(0.0, ge=0.0)


@router.post("/hrv/add", summary="Add an RR interval")
def add_rr_interval(req: RRIntervalRequest) -> Any:
    """Append one R-R interval (ms) to the live HRV buffer."""
    eng = _lazy_bio()
    if eng is None:
        raise HTTPException(503, "Rust engine not available")
    eng.add_rr_interval(req.rr_ms)
    return {"buffer_len": eng.hrv_buffer_len()}


@router.get("/hrv/analyze", summary="Analyse HRV")
def analyze_hrv() -> Any:
    """Compute HRV metrics (RMSSD, SDNN, coherence) from the buffered intervals."""
    eng = _lazy_bio()
    if eng is None:
        raise HTTPException(503, "Rust engine not available")
    result: dict[str, Any] | None = eng.analyze_hrv()
    if result is None:
        return {"status": "insufficient_data", "buffer_len": eng.hrv_buffer_len()}
    return result


@router.post("/eeg/band_powers", summary="EEG band powers")
def eeg_band_powers(req: EEGSignalRequest) -> Any:
    """Return the five band powers, the SMR sub-band and the dominant band of an EEG signal."""
    eng = _lazy_bio()
    if eng is None:
        raise HTTPException(503, "Rust engine not available")
    result: dict[str, Any] = eng.eeg_band_powers(req.signal)
    return result


@router.post("/eeg/peak_frequency", summary="EEG peak frequency")
def eeg_peak_frequency(req: EEGSignalRequest) -> Any:
    """Return the dominant frequency of an EEG signal."""
    eng = _lazy_bio()
    if eng is None:
        raise HTTPException(503, "Rust engine not available")
    freq = eng.eeg_peak_frequency(req.signal)
    return {"peak_hz": freq}


@router.post("/eeg/artifact_check", summary="Check EEG for artifacts")
def eeg_artifact_check(req: EEGSignalRequest) -> Any:
    """Flag whether an EEG segment is contaminated by artifacts."""
    eng = _lazy_bio()
    if eng is None:
        raise HTTPException(503, "Rust engine not available")
    return {"has_artifact": eng.eeg_has_artifact(req.signal)}


@router.post("/coherence", summary="Heart-brain coherence")
def coherence_index(req: CoherenceRequest) -> Any:
    """Compute a coherence index between two biometric signals."""
    eng = _lazy_bio()
    if eng is None:
        raise HTTPException(503, "Rust engine not available")
    idx = eng.coherence_index(req.hrv_signal, req.eeg_signal)
    return {"coherence_index": idx}


@router.get("/loop/state", summary="Closed-loop state")
def loop_state() -> Any:
    """Return the current closed-loop adaptation state."""
    eng = _lazy_loop()
    if eng is None:
        raise HTTPException(503, "Rust engine not available")
    return {"state": eng.session_state}


@router.post("/loop/start", summary="Start the closed loop")
def loop_start() -> Any:
    """Begin closed-loop biometric-driven frequency adaptation."""
    eng = _lazy_loop()
    if eng is None:
        raise HTTPException(503, "Rust engine not available")
    eng.start()
    return {"state": eng.session_state}


@router.post("/loop/stop", summary="Stop the closed loop")
def loop_stop() -> Any:
    """Halt closed-loop adaptation."""
    eng = _lazy_loop()
    if eng is None:
        raise HTTPException(503, "Rust engine not available")
    eng.stop()
    return {"state": eng.session_state}


@router.post("/loop/adapt", summary="Feed the closed loop")
def loop_adapt(req: AdaptationRequest) -> Any:
    """Push a biometric reading and get the adapted target frequency."""
    eng = _lazy_loop()
    if eng is None:
        raise HTTPException(503, "Rust engine not available")
    outcomes = eng.evaluate_rules(req.metrics, req.time_s)
    return {"outcomes": outcomes}
