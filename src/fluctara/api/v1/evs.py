# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evs
"""FastAPI routes for the Entrainment Verification Score engine.

Every signed-in account has its own scorer and session clock, so samples sent by one account
never change another account's baseline, snapshots or summary.
"""

from __future__ import annotations

from dataclasses import dataclass
from time import monotonic
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.evs.scorer import EVSScorer
from fluctara.platform.account_state import AccountState

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

router = APIRouter(prefix="/api/v1/evs", tags=["evs"])

MAX_VOLTAGES_PER_REQUEST = 65536
MAX_HISTORY = 10000


@dataclass
class EvsAccount:
    """One account's scorer and the monotonic start time of its running session."""

    scorer: EVSScorer
    session_start: float | None = None


def _new_account() -> EvsAccount:
    """Build a scorer for an account seen for the first time.

    Raises
    ------
    RuntimeError
        If the compiled Rust extension is not installed.
    """
    return EvsAccount(EVSScorer())


accounts: AccountState[EvsAccount] = AccountState(_new_account)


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


def _elapsed(account: EvsAccount) -> float:
    """Return seconds since the account's session started, or zero without one."""
    if account.session_start is None:
        return 0.0
    return monotonic() - account.session_start


class TargetRequest(BaseModel):
    """A target entrainment frequency above 0 and at most 200 Hz."""

    hz: float = Field(..., gt=0.0, le=200.0)


class SampleRequest(BaseModel):
    """One finite EEG voltage."""

    model_config = ConfigDict(allow_inf_nan=False)
    voltage: float


class SamplesRequest(BaseModel):
    """Up to 65 536 finite EEG voltages in arrival order."""

    model_config = ConfigDict(allow_inf_nan=False)
    voltages: list[float] = Field(..., max_length=MAX_VOLTAGES_PER_REQUEST)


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
    """Add voltages to the baseline being collected."""
    account = _account(user_id)
    for voltage in req.voltages:
        account.scorer.add_baseline_sample(voltage)
    return {"samples_added": len(req.voltages)}


@router.post("/baseline/finalize")
def finalize_baseline(user_id: str = Depends(get_current_user_id)) -> Any:
    """Compute the baseline band powers, or ``null`` under one second of baseline samples."""
    account = _account(user_id)
    return {"baseline": account.scorer.finalize_baseline()}


@router.post("/baseline/stop")
def stop_baseline(user_id: str = Depends(get_current_user_id)) -> Any:
    """Standalone-compatible alias for /baseline/finalize."""
    account = _account(user_id)
    baseline = account.scorer.finalize_baseline()
    if baseline is None:
        return {"status": "error", "error": "Collect at least one second of baseline samples"}
    return {"status": "ok", "baseline_powers": baseline}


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
    """Score one voltage; the snapshot is ``null`` until a window is scored."""
    account = _account(user_id)
    return {"snapshot": account.scorer.add_sample(req.voltage)}


@router.post("/samples")
def add_samples(req: SamplesRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Score voltages in order and return the last snapshot they produced."""
    account = _account(user_id)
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
    """Clear the account's target, baseline, snapshots and session clock."""
    account = _account(user_id)
    account.scorer.reset()
    account.session_start = None
    return {"status": "reset"}
