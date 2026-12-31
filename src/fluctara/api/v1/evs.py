# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evs
"""FastAPI routes for the Entrainment Verification Score engine.

Every signed-in account has its own scorer and session clock, so samples sent by one account
never change another account's baseline, snapshots or summary. The demonstration routes
(``/demo/start``, ``/demo/step``, ``/demo/stop``) score a synthetic signal the server makes from
generator settings with a scorer of their own, so they take no reading and need no choice.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from time import monotonic
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.biometrics.demo_signals import synthetic_eeg
from fluctara.biometrics.processing import (
    EEG_SAMPLE_RATE_RANGE_HZ,
    LEGACY_EEG_SAMPLE_RATE_HZ,
)
from fluctara.evs.scorer import MAX_BASELINE_SECONDS, MAX_BATCH_SAMPLES, EVSScorer
from fluctara.platform.account_state import AccountState

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

router = APIRouter(prefix="/api/v1/evs", tags=["evs"])

MAX_VOLTAGES_PER_REQUEST = MAX_BATCH_SAMPLES
MAX_HISTORY = 10000


@dataclass
class EvsAccount:
    """One account's scorer, locked sample rate (if any), and monotonic session start time."""

    scorer: EVSScorer
    session_start: float | None = None
    sample_rate_locked: float | None = None
    lock: threading.Lock = field(default_factory=threading.Lock)


def _new_account() -> EvsAccount:
    """Build a scorer for an account seen for the first time.

    Returns
    -------
    EvsAccount
        Fresh account state with an independent scorer.

    Notes
    -----
    ``RuntimeError`` — If the compiled Rust extension is not installed.
    """
    return EvsAccount(EVSScorer())


accounts: AccountState[EvsAccount] = AccountState(_new_account)
demo_accounts: AccountState[EvsAccount] = AccountState(_new_account)
"""Each account's demonstration scorer: synthetic windows only, apart from :data:`accounts`."""

DEMO_SAMPLE_RATE = 256.0
"""Sample rate of the demonstration's synthetic EEG, in Hz."""
DEMO_WINDOW = 256
"""Samples in each demonstration step (one second, one scored window)."""
DEMO_BASELINE_SAMPLES = 512
"""Samples of the synthetic resting baseline the demonstration starts from."""
DEMO_BASELINE_AMPLITUDE = 10.0
"""Amplitude of the target rhythm in the resting baseline: a weak presence, so the score rises."""


def forget_evs_readings(user_id: str, db: Session) -> int:
    """Drop ``user_id``'s EVS scorer with its baseline, scored windows and session clock.

    The ``PUR-BIOMETRIC`` withdrawal calls this through
    :data:`fluctara.privacy.biometric_retention.BIOMETRIC_FORGETTERS`. The scorer lives in
    process memory, so ``db`` is not needed, and none is created just to forget it. Returns
    1 when the account held one and 0 otherwise.
    """
    del db
    return 0 if accounts.pop(user_id) is None else 1


def _account(user_id: str) -> EvsAccount:
    """Return the caller's EVS state; 503 when the engine is not installed.

    Called inside each route, after request validation, so an invalid request is a 422 and
    creates no state.
    """
    try:
        return accounts.get(user_id)
    except RuntimeError:
        raise HTTPException(503, "Rust engine not available") from None


def _demo_account(user_id: str) -> EvsAccount:
    """Return the caller's demonstration scorer; 503 when the engine is not installed."""
    try:
        return demo_accounts.get(user_id)
    except RuntimeError:
        raise HTTPException(503, "Rust engine not available") from None


def _elapsed(account: EvsAccount) -> float:
    """Return seconds since the account's session started, or zero without one."""
    if account.session_start is None:
        return 0.0
    return monotonic() - account.session_start


def _ensure_sample_rate(account: EvsAccount, sample_rate: float | None) -> None:
    """Lock the account's scorer to the first sample request's rate; refuse rate changes.

    Omitted ``sample_rate`` resolves to :data:`LEGACY_EEG_SAMPLE_RATE_HZ` (256 Hz). Once any
    sample request locks a rate, later requests at a different rate (including omitting
    ``sample_rate`` after locking a non-256 Hz rate) fail closed with HTTP 409 until
    ``POST /api/v1/evs/reset`` clears the scorer.
    """
    rate = LEGACY_EEG_SAMPLE_RATE_HZ if sample_rate is None else sample_rate
    with account.lock:
        locked = account.sample_rate_locked
        if locked is not None:
            if rate != locked:
                raise HTTPException(
                    409,
                    f"EVS scorer is locked to {locked:g} Hz; cannot score {rate:g} Hz samples "
                    "without calling POST /api/v1/evs/reset",
                )
            return
        current_rate = account.scorer.sample_rate
        if rate != current_rate:
            try:
                account.scorer.retune(rate)
            except RuntimeError:
                raise HTTPException(
                    409, "an EVS scorer that holds samples cannot change its sample rate"
                ) from None
        account.sample_rate_locked = rate


class TargetRequest(BaseModel):
    """A target entrainment frequency above 0 and at most 200 Hz."""

    hz: float = Field(..., gt=0.0, le=200.0)


class SampleRequest(BaseModel):
    """One finite EEG voltage and optional stream sample rate in hertz (64–4 096)."""

    model_config = ConfigDict(allow_inf_nan=False)
    voltage: float
    sample_rate: float | None = Field(
        None,
        ge=EEG_SAMPLE_RATE_RANGE_HZ[0],
        le=EEG_SAMPLE_RATE_RANGE_HZ[1],
        description="Stream sample rate in hertz (64–4096); defaults to 256 Hz when omitted.",
    )


class SamplesRequest(BaseModel):
    """Up to 65 536 finite EEG voltages in arrival order and optional sample rate (64–4 096 Hz)."""

    model_config = ConfigDict(allow_inf_nan=False)
    voltages: list[float] = Field(..., max_length=MAX_VOLTAGES_PER_REQUEST)
    sample_rate: float | None = Field(
        None,
        ge=EEG_SAMPLE_RATE_RANGE_HZ[0],
        le=EEG_SAMPLE_RATE_RANGE_HZ[1],
        description="Stream sample rate in hertz (64–4096); defaults to 256 Hz when omitted.",
    )


class DemoStartRequest(BaseModel):
    """The target frequency of a demonstration session; it carries no reading."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    target_hz: float = Field(..., gt=0.0, le=100.0, description="Target entrainment frequency")


class DemoStepRequest(BaseModel):
    """Generator settings for one demonstration second; it carries no reading."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    actual_hz: float = Field(..., gt=0.0, le=100.0, description="Dominant synthetic EEG rhythm")
    step: int = Field(..., ge=1, le=10_000_000, description="Step number, from 1")


@router.post("/demo/start")
def start_demo(req: DemoStartRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Start a demonstration session on a synthetic resting baseline.

    The caller's demonstration scorer is reset, aimed at ``target_hz``, given two seconds of
    synthetic resting EEG with a weak target rhythm as its baseline, and its session clock is
    started. The caller's own scorer, baseline and history are not touched.
    """
    account = _demo_account(user_id)
    account.scorer.reset()
    account.scorer.set_target(req.target_hz)
    account.scorer.start_baseline()
    for voltage in synthetic_eeg(
        req.target_hz,
        DEMO_SAMPLE_RATE,
        DEMO_BASELINE_SAMPLES,
        0,
        amplitude=DEMO_BASELINE_AMPLITUDE,
    ):
        account.scorer.add_baseline_sample(voltage)
    baseline = account.scorer.finalize_baseline()
    account.scorer.set_target(req.target_hz)
    account.session_start = monotonic()
    return {
        "source": "synthetic",
        "target_hz": req.target_hz,
        "baseline": baseline,
        "status": "running",
    }


@router.post("/demo/step")
def step_demo(req: DemoStepRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Score one second of synthetic EEG at ``actual_hz`` with the demonstration scorer.

    Step ``n`` continues the waveform at sample ``(n - 1) * 256``; the answer is the window's
    snapshot, or ``null`` when no window was scored.
    """
    account = _demo_account(user_id)
    last = None
    for voltage in synthetic_eeg(
        req.actual_hz, DEMO_SAMPLE_RATE, DEMO_WINDOW, (req.step - 1) * DEMO_WINDOW
    ):
        result = account.scorer.add_sample(voltage)
        if result is not None:
            last = result
    return {"source": "synthetic", "snapshot": last}


@router.post("/demo/stop")
def stop_demo(user_id: str = Depends(get_current_user_id)) -> Any:
    """Return the demonstration session's summary and stop its clock."""
    account = _demo_account(user_id)
    summary = account.scorer.session_summary(_elapsed(account))
    account.session_start = None
    return {"source": "synthetic", "summary": summary}


@router.post("/target")
def set_target(req: TargetRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Set the target frequency, clearing snapshots and counters but keeping the baseline."""
    account = _account(user_id)
    account.scorer.set_target(req.hz)
    return {"target_hz": req.hz}


@router.post("/baseline/start")
def start_baseline(user_id: str = Depends(get_current_user_id)) -> Any:
    """Start collecting baseline samples."""
    account = _account(user_id)
    account.scorer.start_baseline()
    return {"status": "collecting"}


@router.post("/baseline/sample")
def add_baseline_samples(req: SamplesRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Add voltages to the baseline being collected; EEG voltages need the biometric choice."""
    require_biometric_choice(user_id)
    account = _account(user_id)
    _ensure_sample_rate(account, req.sample_rate)
    if not account.scorer.add_baseline_samples(req.voltages):
        raise HTTPException(
            409,
            f"A baseline holds at most {MAX_BASELINE_SECONDS} s; finalise it or start it again",
        )
    return {"samples_added": len(req.voltages)}


@router.post("/baseline/finalize")
def finalize_baseline(user_id: str = Depends(get_current_user_id)) -> Any:
    """Compute artefact-screened baseline band powers and return the window report."""
    account = _account(user_id)
    baseline = account.scorer.finalize_baseline()
    report = account.scorer.last_baseline_report()
    return {"baseline": baseline, "baseline_report": report}


@router.post("/baseline/stop")
def stop_baseline(user_id: str = Depends(get_current_user_id)) -> Any:
    """Standalone-compatible alias for /baseline/finalize with caller-safe refusal reason."""
    account = _account(user_id)
    baseline = account.scorer.finalize_baseline()
    report = account.scorer.last_baseline_report()
    if baseline is None:
        reason = (
            report.get("refusal_reason")
            if isinstance(report, dict) and report.get("refusal_reason")
            else "Collect at least one second of baseline samples"
        )
        return {"status": "error", "error": reason, "baseline_report": report}
    return {"status": "ok", "baseline_powers": baseline, "baseline_report": report}


@router.post("/session/start")
def start_session(req: TargetRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Set the target and start the session clock."""
    account = _account(user_id)
    account.scorer.set_target(req.hz)
    account.session_start = monotonic()
    return {"target_hz": req.hz, "status": "running"}


@router.post("/session/stop")
def stop_session(user_id: str = Depends(get_current_user_id)) -> Any:
    """Return the session summary and stop the session clock."""
    account = _account(user_id)
    summary = account.scorer.session_summary(_elapsed(account))
    account.session_start = None
    return {"summary": summary}


@router.get("/session/summary")
def get_session_summary(user_id: str = Depends(get_current_user_id)) -> Any:
    """Return the current session summary without stopping the session."""
    account = _account(user_id)
    return account.scorer.session_summary(_elapsed(account))


@router.post("/sample")
def add_sample(req: SampleRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Score one voltage; the snapshot is ``null`` until a window is scored.

    An EEG voltage is a reading, so the biometric choice is needed.
    """
    require_biometric_choice(user_id)
    account = _account(user_id)
    _ensure_sample_rate(account, req.sample_rate)
    return {"snapshot": account.scorer.add_sample(req.voltage)}


@router.post("/samples")
def add_samples(req: SamplesRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Score voltages in order and return the last snapshot; they need the biometric choice."""
    require_biometric_choice(user_id)
    account = _account(user_id)
    _ensure_sample_rate(account, req.sample_rate)
    last = None
    for voltage in req.voltages:
        result = account.scorer.add_sample(voltage)
        if result is not None:
            last = result
    return {"snapshot": last, "samples_processed": len(req.voltages)}


@router.get("/samples")
def get_samples(
    n: int = Query(50, ge=1, le=MAX_HISTORY), user_id: str = Depends(get_current_user_id)
) -> Any:
    """Return up to ``n`` recent scored windows (the same list as /history)."""
    account = _account(user_id)
    return {"samples": account.scorer.history(n)}


@router.get("/snapshot")
def get_snapshot(user_id: str = Depends(get_current_user_id)) -> Any:
    """Return the most recent snapshot, or ``null`` before any window was scored."""
    account = _account(user_id)
    return {"snapshot": account.scorer.latest_snapshot()}


@router.get("/history")
def get_history(
    n: int = Query(50, ge=1, le=MAX_HISTORY), user_id: str = Depends(get_current_user_id)
) -> Any:
    """Return up to ``n`` recent snapshots and how many the session produced."""
    account = _account(user_id)
    return {"history": account.scorer.history(n), "count": account.scorer.snapshot_count}


@router.post("/reset")
def reset_engine(user_id: str = Depends(get_current_user_id)) -> Any:
    """Clear the account's target, baseline, snapshots, locked sample rate and session clock."""
    account = _account(user_id)
    with account.lock:
        account.scorer.reset()
        account.session_start = None
        account.sample_rate_locked = None
    return {"status": "reset"}
