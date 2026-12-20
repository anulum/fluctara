# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ARSIS Closed-Loop Compatibility
"""Standalone-compatible ARSIS closed-loop bridge routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.intelligence.arsis_closedloop_compat import (
    get_arsis_closedloop_bridge,
    get_arsis_closedloop_status,
)
from fluctara.refusals import refusal_detail

router = APIRouter(prefix="/api/v2/arsis-closedloop", tags=["ARSIS-ClosedLoop Integration"])


class SetModeRequest(BaseModel):
    """Choose manual or heuristic automation mode.

    Attributes
    ----------
    mode : str
        Manual, semi_auto or full_auto editorial automation policy.
    """

    mode: str = Field(..., description="Integration mode: manual, semi_auto, full_auto")


class ManualApplyRequest(BaseModel):
    """Supply a manual parameter suggestion with an editorial rank, not efficacy.

    Attributes
    ----------
    model_config
        Pydantic validation settings for the request.
    goal : str
        Declared editorial goal; no clinical benefit is promised.
    protocol_name : str
        Stable editorial catalogue name.
    frequency_hz : float
        Declared frequency in Hz, not an observed delivered frequency.
    duration_minutes : int
        Declared duration in minutes, not proof of completed playback.
    confidence : float
        Dimensionless editorial rank on 0–1; not a calibrated efficacy probability.
    """

    model_config = ConfigDict(allow_inf_nan=False)
    goal: str
    protocol_name: str
    frequency_hz: float
    duration_minutes: int = 20
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class EffectivenessRequest(BaseModel):
    """Supply a subjective rating for the owner's last applied suggestion.

    Attributes
    ----------
    score : float
        Finite subjective user rating on 0–1; HTTP clients cannot select its source.
    """

    score: float = Field(..., ge=0.0, le=1.0)


@router.get("/status")
def get_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Report the caller's automation state and labelled subjective rating mean.

    Parameters
    ----------
    user_id : str
        Authenticated account selected by the dependency; request/path data cannot replace
        it.

    Returns
    -------
    dict[str, Any]
        Per-owner automation state, current parameters, pending/last decisions and
        explicitly user_rating mean (None before ratings). monitor_error reports
        recommendation unavailability.
    """
    return get_arsis_closedloop_status(user_id)


@router.post("/start")
def start_bridge(
    session_id: str | None = None,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Start the caller's bridge; absent biometric context does not become a measurement.

    Parameters
    ----------
    session_id : str | None
        Outcome or session identifier; bridge start generates a process session label when
        omitted.
    user_id : str
        Authenticated account selected by the dependency; request/path data cannot replace
        it.

    Returns
    -------
    dict[str, Any]
        Started bridge session label and configured editorial mode for the authenticated
        owner.
    """
    return get_arsis_closedloop_bridge(user_id).start(session_id=session_id)


@router.post("/stop")
def stop_bridge(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Stop the caller's recommendation monitor.

    Parameters
    ----------
    user_id : str
        Authenticated account selected by the dependency; request/path data cannot replace
        it.

    Returns
    -------
    dict[str, Any]
        Stopped bridge status and adaptation count; the underlying loop is not stopped by
        this route.
    """
    return get_arsis_closedloop_bridge(user_id).stop()


@router.post("/mode")
def set_mode(
    request: SetModeRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Set the caller's manual, semi-automatic or automatic editorial policy.

    Parameters
    ----------
    request : SetModeRequest
        Requested manual, semi_auto or full_auto mode string.
    user_id : str
        Authenticated account selected by the dependency; request/path data cannot replace
        it.

    Returns
    -------
    dict[str, Any]
        status=ok and the selected mode string.

    Raises
    ------
    HTTPException
        Status 400 when the integration mode is unsupported.
    """
    bridge = get_arsis_closedloop_bridge(user_id)
    try:
        mode = bridge.set_mode(request.mode)
    except ValueError as exc:
        raise HTTPException(
            status_code=400, detail=refusal_detail(exc, "Invalid integration mode")
        ) from exc
    return {"status": "ok", "mode": mode.value}


@router.post("/apply")
def manual_apply(
    request: ManualApplyRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Apply a caller-supplied parameter suggestion under existing frequency bounds.

    Parameters
    ----------
    request : ManualApplyRequest
        Declared goal/protocol, frequency in Hz and editorial rank on 0–1; duration is a
        retained suggestion field.
    user_id : str
        Authenticated account selected by the dependency; request/path data cannot replace
        it.

    Returns
    -------
    dict[str, Any]
        Applied parameters, updates and decisions with explicit editorial confidence kind;
        success reflects recorded decisions, not physiological benefit.
    """
    result = get_arsis_closedloop_bridge(user_id).manual_apply(request.model_dump())
    return {
        "success": result.success,
        "parameters": result.parameters_after,
        "applied_updates": result.applied_updates,
        "decisions": result.applied_decisions,
        "confidence_kind": result.confidence_kind,
        "error": result.error_message,
    }


@router.post("/effectiveness")
def record_effectiveness(
    request: EffectivenessRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Record a subjective rating for the caller's applied suggestion.

    Parameters
    ----------
    request : EffectivenessRequest
        Validated subjective rating on 0–1, with its goal/protocol key where that model
        exposes one.
    user_id : str
        Authenticated account selected by the dependency; request/path data cannot replace
        it.

    Returns
    -------
    dict[str, Any]
        Subjective score, last-50 process rating mean, samples and persisted_to_arsis.
        Associated ARSIS writes finish before process-cache publication; unassociated
        ratings remain process-local.
    """
    return get_arsis_closedloop_bridge(user_id).record_effectiveness(request.score)
