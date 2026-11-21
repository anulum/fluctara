# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Biometrics
"""FastAPI routes for biometric signal processing and closed-loop control.

Every signed-in account has its own HRV buffer and closed-loop controller, so R-R intervals
or loop commands sent by one account never change another account's analysis or loop state.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.biometrics.observation_replay import ObservationReplay, replay_observation_fixture
from fluctara.biometrics.processing import BiometricsAnalyzer, ClosedLoopController
from fluctara.platform.account_state import AccountState

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

router = APIRouter(prefix="/api/v1/biometrics", tags=["biometrics"])

MAX_SIGNAL_SAMPLES = 65536

analyzers: AccountState[BiometricsAnalyzer] = AccountState(BiometricsAnalyzer)
loops: AccountState[ClosedLoopController] = AccountState(ClosedLoopController)


def forget_biometric_buffers(user_id: str, db: Session) -> int:
    """Drop ``user_id``'s buffered R-R intervals and closed-loop controller.

    The ``PUR-BIOMETRIC`` withdrawal calls this through
    :data:`fluctara.privacy.biometric_retention.BIOMETRIC_FORGETTERS`. Both live in process
    memory, so ``db`` is not needed, and nothing is created just to forget it. Returns how
    many of the two the account held.
    """
    del db
    held = (analyzers.pop(user_id), loops.pop(user_id))
    return sum(instance is not None for instance in held)


@router.get("/observation/replay", response_model=ObservationReplay)
def observation_replay(user_id: str = Depends(get_current_user_id)) -> ObservationReplay:
    """Replay fixed non-human EDF samples through the real acquisition monitor.

    No live device, personal subject, persistence or EEG spectral inference is
    involved. Authentication is still required to keep the workspace private.
    """
    del user_id
    try:
        return replay_observation_fixture()
    except (OSError, RuntimeError, ValueError, NotImplementedError) as exc:
        raise HTTPException(503, "Observation replay unavailable") from exc


def _analyzer(user_id: str) -> BiometricsAnalyzer:
    """Return the caller's analyzer; 503 when the engine is not installed.

    Called inside each route, after request validation, so an invalid request is a 422 and
    creates no state.
    """
    try:
        return analyzers.get(user_id)
    except RuntimeError:
        raise HTTPException(503, "Rust engine not available") from None


def _loop(user_id: str) -> ClosedLoopController:
    """Return the caller's closed-loop controller; 503 when the engine is not installed."""
    try:
        return loops.get(user_id)
    except RuntimeError:
        raise HTTPException(503, "Rust engine not available") from None


class RRIntervalRequest(BaseModel):
    """One R-R interval in milliseconds, 200–2500."""

    rr_ms: float = Field(..., ge=200.0, le=2500.0)


class EEGSignalRequest(BaseModel):
    """A single-channel EEG segment of 64 to 65 536 finite samples."""

    model_config = ConfigDict(allow_inf_nan=False)
    signal: list[float] = Field(..., min_length=64, max_length=MAX_SIGNAL_SAMPLES)


class CoherenceRequest(BaseModel):
    """An HRV series and an EEG series, 4 to 65 536 finite values each."""

    model_config = ConfigDict(allow_inf_nan=False)
    hrv_signal: list[float] = Field(..., min_length=4, max_length=MAX_SIGNAL_SAMPLES)
    eeg_signal: list[float] = Field(..., min_length=4, max_length=MAX_SIGNAL_SAMPLES)


class AdaptationRequest(BaseModel):
    """Up to 16 finite metric values and the session time they were observed at."""

    model_config = ConfigDict(allow_inf_nan=False)
    metrics: list[float] = Field(..., min_length=1, max_length=16)
    time_s: float = Field(0.0, ge=0.0)


@router.post("/hrv/add", summary="Add an RR interval")
def add_rr_interval(req: RRIntervalRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Append one R-R interval (ms) to the caller's HRV buffer."""
    analyzer = _analyzer(user_id)
    analyzer.add_rr_interval(req.rr_ms)
    return {"buffer_len": analyzer.hrv_buffer_len()}


@router.get("/hrv/analyze", summary="Analyse HRV")
def analyze_hrv(user_id: str = Depends(get_current_user_id)) -> Any:
    """Compute HRV metrics (RMSSD, SDNN, coherence) from the caller's buffered intervals."""
    analyzer = _analyzer(user_id)
    result = analyzer.analyze_hrv()
    if result is None:
        return {"status": "insufficient_data", "buffer_len": analyzer.hrv_buffer_len()}
    return result


@router.post("/eeg/band_powers", summary="EEG band powers")
def eeg_band_powers(req: EEGSignalRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Return the five band powers, the SMR sub-band and the dominant band of an EEG signal."""
    analyzer = _analyzer(user_id)
    return analyzer.eeg_band_powers(req.signal)


@router.post("/eeg/peak_frequency", summary="EEG peak frequency")
def eeg_peak_frequency(req: EEGSignalRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Return the dominant frequency of an EEG signal."""
    analyzer = _analyzer(user_id)
    return {"peak_hz": analyzer.eeg_peak_frequency(req.signal)}


@router.post("/eeg/artifact_check", summary="Check EEG for artifacts")
def eeg_artifact_check(req: EEGSignalRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Flag whether an EEG segment is contaminated by artifacts."""
    analyzer = _analyzer(user_id)
    return {"has_artifact": analyzer.eeg_has_artifact(req.signal)}


@router.post("/coherence", summary="Heart-brain coherence")
def coherence_index(req: CoherenceRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Compute a coherence index between two biometric signals."""
    analyzer = _analyzer(user_id)
    return {"coherence_index": analyzer.coherence_index(req.hrv_signal, req.eeg_signal)}


@router.get("/loop/state", summary="Closed-loop state")
def loop_state(user_id: str = Depends(get_current_user_id)) -> Any:
    """Return the caller's closed-loop adaptation state."""
    loop = _loop(user_id)
    return {"state": loop.session_state}


@router.post("/loop/start", summary="Start the closed loop")
def loop_start(user_id: str = Depends(get_current_user_id)) -> Any:
    """Begin the caller's closed-loop biometric-driven frequency adaptation."""
    loop = _loop(user_id)
    loop.start()
    return {"state": loop.session_state}


@router.post("/loop/stop", summary="Stop the closed loop")
def loop_stop(user_id: str = Depends(get_current_user_id)) -> Any:
    """Halt the caller's closed-loop adaptation."""
    loop = _loop(user_id)
    loop.stop()
    return {"state": loop.session_state}


@router.post("/loop/adapt", summary="Feed the closed loop")
def loop_adapt(req: AdaptationRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Evaluate the adaptation rules for a biometric reading and return their outcomes.

    The metrics are biometric, so the call needs the explicit ``PUR-BIOMETRIC`` choice
    (:func:`require_biometric_choice`).
    """
    require_biometric_choice(user_id)
    loop = _loop(user_id)
    return {"outcomes": loop.evaluate_rules(req.metrics, req.time_s)}
