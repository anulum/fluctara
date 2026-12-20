# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Account-owned SSGF geometry routes
"""Serve each authenticated account's bounded, transient compiled geometry."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from typing_extensions import TypedDict

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.ssgf_workspace import router as workspace_router
from fluctara.platform.account_state import AccountState
from fluctara.scpn.ssgf import SSGFBridge
from fluctara.scpn.ssgf_contract import (
    MAX_MICRO_STEPS,
    MAX_OUTER_STEPS,
    MAX_SEED,
    SSGF_LAYERS,
    SSGFRefusal,
    SSGFUnavailable,
)
from fluctara.scpn.ssgf_types import SSGFAudioMapping, SSGFL16Weights, SSGFRun, SSGFState

router = APIRouter(prefix="/api/v1/ssgf", tags=["ssgf"])
router.include_router(workspace_router)
accounts: AccountState[SSGFBridge] = AccountState(SSGFBridge)


class InitResponse(TypedDict):
    """Successful initialisation always represents the actual compiled engine."""

    status: str
    has_rust: bool


def _get_bridge(user_id: str) -> SSGFBridge:
    """Lazily obtain only the verified caller's geometry.

    Parameters
    ----------
    user_id : str
        Account identity already verified by the route dependency.

    Returns
    -------
    SSGFBridge
        Current account-owned geometry, or a newly initialised default engine.

    Raises
    ------
    HTTPException
        Status 503 when the actual compiled engine is unavailable.
    """
    try:
        return accounts.get(user_id)
    except SSGFUnavailable:
        raise HTTPException(503, "SSGF compiled engine is unavailable.") from None


@router.post("/init")
def ssgf_init(
    n: int = Query(SSGF_LAYERS, ge=SSGF_LAYERS, le=SSGF_LAYERS),
    lr_z: float = Query(0.01, ge=0.0, le=1.0),
    n_micro: int = Query(10, ge=1, le=MAX_MICRO_STEPS),
    noise_amp: float = Query(0.02, ge=0.0, le=1.0),
    pgbo_enabled: bool = True,
    seed: int = Query(42, ge=0, le=MAX_SEED),
    apply_l16_weights: bool = False,
    user_id: str = Depends(get_current_user_id),
) -> InitResponse:
    """Replace the caller's geometry only after successful native construction.

    Parameters
    ----------
    n : int
        Canonical layer count, exactly 16.
    lr_z : float
        Finite native learning rate and noise amplitude in [0, 1].
    n_micro : int
        Native Euler-Maruyama iterations per outer cycle, from 1 to 100.
    noise_amp : float
        Finite native learning rate and noise amplitude in [0, 1].
    pgbo_enabled : bool
        Enable the native phase-geometry bridge operator.
    seed : int
        Unsigned 64-bit deterministic seed.
    apply_l16_weights : bool
        Apply bounded L16 PI outputs ``(lambda7, lambda8, lambda10)`` to active
        ``c7/c8/c10`` weights. Defaults to ``False``.
    user_id : str
        Verified authenticated account identity, supplied by the dependency.

    Returns
    -------
    InitResponse
        Initialised status and confirmation that the actual extension was used.

    Raises
    ------
    HTTPException
        Status 503 when the actual compiled engine is unavailable.

    Notes
    -----
    FastAPI rejects out-of-range query parameters with documented status 422.
    A rejected request leaves the caller's previous geometry in place.
    """
    try:
        candidate = SSGFBridge(
            n=n,
            lr_z=lr_z,
            n_micro=n_micro,
            noise_amp=noise_amp,
            pgbo_enabled=pgbo_enabled,
            seed=seed,
            apply_l16_weights=apply_l16_weights,
        )
    except SSGFUnavailable:
        raise HTTPException(503, "SSGF compiled engine is unavailable.") from None
    accounts.set(user_id, candidate)
    return {"status": "initialized", "has_rust": True}


@router.post("/step")
def ssgf_step(
    n_outer: int = Query(1, ge=1, le=MAX_OUTER_STEPS),
    user_id: str = Depends(get_current_user_id),
) -> SSGFRun:
    """Advance only the caller's geometry and return an atomic log/audio result.

    Parameters
    ----------
    n_outer : int
        Requested outer cycles, from 1 to 100, within 200 cumulative cycles.
    user_id : str
        Verified authenticated account identity, supplied by the dependency.

    Returns
    -------
    SSGFRun
        Twelve-field logs and seventeen-field audio intent from one advancement.

    Raises
    ------
    HTTPException
        Status 422 for exhausted session allowance, or 503 without the extension.
    """
    try:
        return _get_bridge(user_id).advance(n_outer)
    except SSGFRefusal as refusal:
        raise HTTPException(422, {"code": refusal.code, "message": refusal.message}) from None


@router.get("/state")
def ssgf_state(user_id: str = Depends(get_current_user_id)) -> SSGFState:
    """Read the caller's atomic coherence/count snapshot, initialising lazily.

    Parameters
    ----------
    user_id : str
        Verified authenticated account identity, supplied by the dependency.

    Returns
    -------
    SSGFState
        Dimensionless native coherence and cumulative completed cycle count.

    Notes
    -----
    ``HTTPException`` — Status 503 when the actual compiled engine is unavailable.
    """
    return _get_bridge(user_id).state()


@router.get("/audio")
def ssgf_audio(user_id: str = Depends(get_current_user_id)) -> SSGFAudioMapping:
    """Read the caller's native seventeen-field audio intent, initialising lazily.

    Parameters
    ----------
    user_id : str
        Verified authenticated account identity, supplied by the dependency.

    Returns
    -------
    SSGFAudioMapping
        Native frequencies in Hz, angle in degrees and model observables.

    Notes
    -----
    ``HTTPException`` — Status 503 when the actual compiled engine is unavailable.
    """
    return _get_bridge(user_id).audio_mapping()


@router.get("/weights")
def ssgf_weights(user_id: str = Depends(get_current_user_id)) -> SSGFL16Weights:
    """Read the caller's active C7/C8/C10 cost weights and latest L16 PI lambdas.

    Parameters
    ----------
    user_id : str
        Verified authenticated account identity, supplied by the dependency.

    Returns
    -------
    SSGFL16Weights
        Active weight adaptation flag, weights, and latest ``(lambda7, lambda8, lambda10)``.

    Notes
    -----
    ``HTTPException`` — Status 503 when the actual compiled engine is unavailable.
    """
    return _get_bridge(user_id).active_weights()


@router.post("/reset")
def ssgf_reset(user_id: str = Depends(get_current_user_id)) -> dict[str, str]:
    """Forget only the caller's geometry; the next read creates a fresh engine.

    Parameters
    ----------
    user_id : str
        Verified authenticated account identity, supplied by the dependency.

    Returns
    -------
    dict[str, str]
        Reset status; reset succeeds even when the native extension is absent.
    """
    accounts.discard(user_id)
    return {"status": "reset"}
