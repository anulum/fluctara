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
The demonstration lab (``POST /demo/step``) analyses a synthetic signal the server makes from
generator settings, in a buffer of its own, so it takes no reading and needs no choice.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import (
    biometric_choice_given,
    get_rights_store,
    require_biometric_choice,
)
from fluctara.biometrics.demo_signals import simulated_rr_interval, synthetic_eeg
from fluctara.biometrics.observation_replay import ObservationReplay, replay_observation_fixture
from fluctara.biometrics.processing import (
    EEG_SAMPLE_RATE_RANGE_HZ,
    BiometricsAnalyzer,
    ClosedLoopController,
)
from fluctara.platform.account_state import AccountState
from fluctara.privacy.registry import PURPOSE_REGISTRY_VERSION, notice_version_for
from fluctara.privacy.score_retention import score_write
from fluctara.refusals import refusal_detail

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

router = APIRouter(prefix="/api/v1/biometrics", tags=["biometrics"])

MAX_SIGNAL_SAMPLES = 65536


analyzers: AccountState[BiometricsAnalyzer] = AccountState(BiometricsAnalyzer)
loops: AccountState[ClosedLoopController] = AccountState(ClosedLoopController)


@dataclass
class _Window:
    """The eligible grant that an account's engines in :data:`analyzers` and :data:`loops` serve.

    A window the registry has just created is not bound, so engines that outlived an expired
    window are dropped instead of being reused under an unknown grant.
    """

    sequence: int | None = None
    bound: bool = False
    user_id: str = ""


_windows = AccountState(_Window)
demo_analyzers: AccountState[BiometricsAnalyzer] = AccountState(BiometricsAnalyzer)
"""Each account's demonstration buffer: synthetic intervals only, separate from live readings."""

DEMO_SAMPLE_RATE = 256.0
"""Sample rate of the demonstration lab's synthetic EEG, in Hz."""
DEMO_EEG_WINDOW = 256
"""Samples in each step's synthetic EEG window."""


def forget_biometric_buffers(user_id: str, db: Session) -> int:
    """Drop ``user_id``'s buffered R-R intervals and closed-loop controller.

    The ``PUR-BIOMETRIC`` withdrawal calls this through
    :data:`fluctara.privacy.biometric_retention.BIOMETRIC_FORGETTERS`. Both live in process
    memory, so ``db`` is not needed, and nothing is created just to forget it. Returns how
    many of the two the account held.
    """
    del db
    with score_write(user_id, False):
        _windows.discard(user_id)
        held = (analyzers.pop(user_id), loops.pop(user_id))
        return sum(engine is not None for engine in held)


def _drop(user_id: str) -> None:
    """Forget the account's grant binding and both of its engines."""
    _windows.discard(user_id)
    analyzers.discard(user_id)
    loops.discard(user_id)


def _decision(user_id: str, authorize: Callable[[str], None] | None) -> int | None:
    """Identify an eligible decision and reject new readings when the gate is closed."""
    sequence = get_rights_store().latest_grant_sequence(user_id, "PUR-BIOMETRIC")
    if authorize is None:
        return sequence if biometric_choice_given(user_id) else None
    try:
        authorize(user_id)
    except HTTPException:
        _drop(user_id)
        raise
    return sequence


@contextmanager
def _live_window(user_id: str, authorize: Callable[[str], None] | None = None) -> Iterator[_Window]:
    """Serialize with local cleanup and reject a remote change during computation.

    Read-only queries and loop controls still work without a grant, but cannot
    reuse the previous grant's analyzer or controller. A regrant has its own
    sequence even when both journal writes share a timestamp.
    """
    with score_write(user_id, False):
        sequence = _decision(user_id, authorize)
        window = _windows.get(user_id)
        if not window.bound or window.sequence != sequence:
            _drop(user_id)
            window = _Window(sequence, bound=True, user_id=user_id)
            _windows.set(user_id, window)
        yield window
        if _decision(user_id, authorize) != sequence:
            _drop(user_id)
            raise HTTPException(
                403,
                detail={
                    "code": "privacy_choice_required",
                    "reason": "choice_changed",
                    "purpose": "PUR-BIOMETRIC",
                    "notice_version": notice_version_for("PUR-BIOMETRIC"),
                    "registry_version": PURPOSE_REGISTRY_VERSION,
                },
            )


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


def _analyzer(window: _Window) -> BiometricsAnalyzer:
    """Return the caller's analyzer; 503 when the engine is not installed.

    Called inside each route, after request validation, so an invalid request is a 422 and
    creates no state.
    """
    try:
        return analyzers.get(window.user_id, BiometricsAnalyzer)
    except RuntimeError:
        raise HTTPException(503, "Rust engine not available") from None


def _loop(window: _Window) -> ClosedLoopController:
    """Return the caller's closed-loop controller; 503 when the engine is not installed."""
    try:
        return loops.get(window.user_id, ClosedLoopController)
    except RuntimeError:
        raise HTTPException(503, "Rust engine not available") from None


class RRIntervalRequest(BaseModel):
    """One R-R interval in milliseconds, 200–2500."""

    rr_ms: float = Field(..., ge=200.0, le=2500.0)


class EEGSignalRequest(BaseModel):
    """A single-channel EEG segment of 64 to 65 536 finite samples."""

    model_config = ConfigDict(allow_inf_nan=False)
    signal: list[float] = Field(..., min_length=64, max_length=MAX_SIGNAL_SAMPLES)


class EEGSpectralRequest(EEGSignalRequest):
    """A single-channel EEG segment and optional sample rate for spectral analysis."""

    sample_rate: float | None = Field(
        None,
        ge=EEG_SAMPLE_RATE_RANGE_HZ[0],
        le=EEG_SAMPLE_RATE_RANGE_HZ[1],
        description="Stream sample rate in hertz (64–4096); defaults to 256 Hz when omitted.",
    )


class CoherenceRequest(BaseModel):
    """An HRV series and an EEG series, 4 to 65 536 finite values each."""

    model_config = ConfigDict(allow_inf_nan=False)
    hrv_signal: list[float] = Field(..., min_length=4, max_length=MAX_SIGNAL_SAMPLES)
    eeg_signal: list[float] = Field(..., min_length=4, max_length=MAX_SIGNAL_SAMPLES)


class DemoStepRequest(BaseModel):
    """Generator settings for one step of the demonstration lab; it carries no reading."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    coherence: float = Field(..., ge=0.0, le=1.0, description="Demonstration coherence")
    step: int = Field(..., ge=1, le=10_000_000, description="Step number, from 1")
    brain_hz: float = Field(..., gt=0.0, le=100.0, description="Dominant synthetic EEG rhythm")
    restart: bool = Field(False, description="Empty the demonstration buffer first")


class AdaptationRequest(BaseModel):
    """Up to 16 finite metric values and the session time they were observed at."""

    model_config = ConfigDict(allow_inf_nan=False)
    metrics: list[float] = Field(..., min_length=1, max_length=16)
    time_s: float = Field(0.0, ge=0.0)


@router.post("/hrv/add", summary="Add an RR interval")
def add_rr_interval(req: RRIntervalRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Append one R-R interval (ms) to the caller's HRV buffer; it needs the biometric choice."""
    with _live_window(user_id, require_biometric_choice) as window:
        analyzer = _analyzer(window)
        analyzer.add_rr_interval(req.rr_ms)
        return {"buffer_len": analyzer.hrv_buffer_len()}


@router.get("/hrv/analyze", summary="Analyse HRV")
def analyze_hrv(user_id: str = Depends(get_current_user_id)) -> Any:
    """Compute HRV metrics (RMSSD, SDNN, coherence) from the caller's buffered intervals."""
    with _live_window(user_id) as window:
        analyzer = _analyzer(window)
        result = analyzer.analyze_hrv()
        if result is None:
            return {"status": "insufficient_data", "buffer_len": analyzer.hrv_buffer_len()}
        return result


@router.post("/demo/step", summary="One step of the synthetic demonstration lab")
def demo_step(req: DemoStepRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Make and analyse one step of synthetic heart and brain signals.

    The server makes the step's R-R interval and a 256-sample EEG window at ``brain_hz``
    (:mod:`fluctara.biometrics.demo_signals`), adds the interval to the caller's demonstration
    buffer, emptied first when ``restart`` is set, and answers the same analyses the reading
    routes give, marked ``source: synthetic``. No reading is received, so no choice is needed,
    and the caller's own HRV buffer is not touched.
    """
    try:
        if req.restart:
            demo_analyzers.discard(user_id)
        analyzer = demo_analyzers.get(user_id)
    except RuntimeError:
        raise HTTPException(503, "Rust engine not available") from None
    rr_ms = simulated_rr_interval(req.coherence, req.step)
    analyzer.add_rr_interval(rr_ms)
    eeg = synthetic_eeg(
        req.brain_hz, DEMO_SAMPLE_RATE, DEMO_EEG_WINDOW, (req.step - 1) * DEMO_EEG_WINDOW
    )
    return {
        "source": "synthetic",
        "rr_ms": rr_ms,
        "buffer_len": analyzer.hrv_buffer_len(),
        "hrv": analyzer.analyze_hrv(),
        "band_powers": analyzer.eeg_band_powers(eeg),
        "peak_hz": analyzer.eeg_peak_frequency(eeg),
        "has_artifact": analyzer.eeg_has_artifact(eeg),
    }


@router.post("/eeg/band_powers", summary="EEG band powers")
def eeg_band_powers(req: EEGSpectralRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Return the five band powers, the SMR sub-band and the dominant band of an EEG signal.

    The signal is a reading, so the biometric choice is needed. When ``sample_rate`` is
    omitted, the analyser's configured 256 Hz applies. Signals shorter than the required
    spectral window are refused with HTTP 422.
    """
    with _live_window(user_id, require_biometric_choice) as window:
        analyzer = _analyzer(window)
        try:
            return analyzer.eeg_band_powers(req.signal, sample_rate=req.sample_rate)
        except ValueError as exc:
            raise HTTPException(
                422, refusal_detail(exc, "Invalid EEG signal or sample rate")
            ) from None


@router.post("/eeg/peak_frequency", summary="EEG peak frequency")
def eeg_peak_frequency(req: EEGSpectralRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Return the dominant frequency of an EEG signal; it needs the biometric choice.

    When ``sample_rate`` is omitted, the analyser's configured 256 Hz applies. Signals shorter
    than the required spectral window are refused with HTTP 422.
    """
    with _live_window(user_id, require_biometric_choice) as window:
        analyzer = _analyzer(window)
        try:
            return {"peak_hz": analyzer.eeg_peak_frequency(req.signal, sample_rate=req.sample_rate)}
        except ValueError as exc:
            raise HTTPException(
                422, refusal_detail(exc, "Invalid EEG signal or sample rate")
            ) from None


@router.post("/eeg/artifact_check", summary="Check EEG for artifacts")
def eeg_artifact_check(req: EEGSignalRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Flag whether an EEG segment is contaminated by artifacts; it needs the biometric choice."""
    with _live_window(user_id, require_biometric_choice) as window:
        analyzer = _analyzer(window)
        return {"has_artifact": analyzer.eeg_has_artifact(req.signal)}


@router.post("/coherence", summary="Heart-brain coherence")
def coherence_index(req: CoherenceRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Compute a coherence index between two biometric signals; it needs the biometric choice."""
    with _live_window(user_id, require_biometric_choice) as window:
        analyzer = _analyzer(window)
        return {"coherence_index": analyzer.coherence_index(req.hrv_signal, req.eeg_signal)}


@router.get("/loop/state", summary="Closed-loop state")
def loop_state(user_id: str = Depends(get_current_user_id)) -> Any:
    """Return the caller's closed-loop adaptation state."""
    with _live_window(user_id) as window:
        loop = _loop(window)
        return {"state": loop.session_state}


@router.post("/loop/start", summary="Start the closed loop")
def loop_start(user_id: str = Depends(get_current_user_id)) -> Any:
    """Begin the caller's closed-loop biometric-driven frequency adaptation."""
    with _live_window(user_id) as window:
        loop = _loop(window)
        loop.start()
        return {"state": loop.session_state}


@router.post("/loop/stop", summary="Stop the closed loop")
def loop_stop(user_id: str = Depends(get_current_user_id)) -> Any:
    """Halt the caller's closed-loop adaptation."""
    with _live_window(user_id) as window:
        loop = _loop(window)
        loop.stop()
        return {"state": loop.session_state}


@router.post("/loop/adapt", summary="Feed the closed loop")
def loop_adapt(req: AdaptationRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Evaluate the adaptation rules for a biometric reading and return their outcomes.

    The metrics are biometric, so the call needs the explicit ``PUR-BIOMETRIC`` choice
    (:func:`require_biometric_choice`).
    """
    with _live_window(user_id, require_biometric_choice) as window:
        loop = _loop(window)
        return {"outcomes": loop.evaluate_rules(req.metrics, req.time_s)}
