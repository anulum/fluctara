# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Theta Gamma
"""Theta-gamma coupling endpoints for memory and cognition.

The session domain (model, protocol catalogue, IAF personalisation, session manager and
service) lives in :mod:`fluctara.protocols.theta_gamma_sessions`, which imports nothing
heavy, so importing this module stays light. This module keeps the process-wide
service, the request models and the routes, and re-exports every name it defined.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.privacy.score_retention import score_write
from fluctara.protocols.theta_gamma_sessions import (
    ATTENTION_PROTOCOL,
    CREATIVITY_PROTOCOL,
    GENUS_PROTOCOL,
    MAX_ACTIVE_SESSIONS,
    MAX_ACTIVE_SESSIONS_PER_OWNER,
    MEMORY_ENCODING_PROTOCOL,
    MEMORY_RETRIEVAL_PROTOCOL,
    PROTOCOL_REGISTRY,
    WORKING_MEMORY_PROTOCOL,
    CognitiveProtocol,
    CognitiveTarget,
    CouplingMode,
    CouplingParameters,
    CouplingPhase,
    CouplingSession,
    IAFPersonalization,
    IAFPersonalizer,
    SessionCapacityError,
    ThetaGammaCouplingManager,
    ThetaGammaCouplingService,
    calculate_optimal_gamma,
    get_cognitive_target_info,
    get_coupling_info,
)

__all__ = [
    "ATTENTION_PROTOCOL",
    "CREATIVITY_PROTOCOL",
    "CognitiveProtocol",
    "CognitiveTarget",
    "CouplingMode",
    "CouplingParameters",
    "CouplingPhase",
    "CouplingSession",
    "GENUS_PROTOCOL",
    "IAFPersonalization",
    "IAFPersonalizer",
    "MAX_ACTIVE_SESSIONS",
    "MAX_ACTIVE_SESSIONS_PER_OWNER",
    "MEMORY_ENCODING_PROTOCOL",
    "MEMORY_RETRIEVAL_PROTOCOL",
    "PROTOCOL_REGISTRY",
    "SessionCapacityError",
    "ThetaGammaAdjustRequest",
    "ThetaGammaCouplingManager",
    "ThetaGammaCouplingService",
    "ThetaGammaStateRequest",
    "ThetaGammaTargetRequest",
    "WORKING_MEMORY_PROTOCOL",
    "adjust_theta_gamma_coupling",
    "calc_optimal_gamma",
    "calculate_optimal_gamma",
    "end_theta_gamma_session",
    "get_cognitive_target_info",
    "get_cognitive_targets",
    "get_coupling_info",
    "get_coupling_modes",
    "get_theta_gamma_protocol_for_goal",
    "get_theta_gamma_protocols",
    "get_theta_gamma_session_state",
    "personalise_theta_gamma_protocol",
    "start_theta_gamma_session",
    "theta_gamma_router",
    "theta_gamma_service",
]


theta_gamma_service = ThetaGammaCouplingService()


theta_gamma_router = APIRouter(prefix="/api/v1/theta-gamma", tags=["theta_gamma"])


class ThetaGammaTargetRequest(BaseModel):
    """Request payload specifying a cognitive target and positive finite IAF."""

    model_config = ConfigDict(allow_inf_nan=False)
    target: str
    iaf_hz: float = Field(gt=0)


class ThetaGammaStateRequest(BaseModel):
    """Request payload querying an active session at a non-negative elapsed time."""

    model_config = ConfigDict(allow_inf_nan=False)
    session_id: str
    elapsed_seconds: float = Field(ge=0)


class ThetaGammaAdjustRequest(BaseModel):
    """Request payload adjusting coupling strength on an owned active session."""

    model_config = ConfigDict(allow_inf_nan=False)
    session_id: str
    delta: float


@theta_gamma_router.get("/protocols", summary="Get all theta-gamma protocols")
async def get_theta_gamma_protocols() -> dict[str, Any]:
    """Return all registered theta-gamma protocols and the catalogue count."""
    return {
        "protocols": theta_gamma_service.get_protocols(),
        "total_count": len(PROTOCOL_REGISTRY),
    }


@theta_gamma_router.get("/protocols/{target}", summary="Get protocol for cognitive goal")
async def get_theta_gamma_protocol_for_goal(target: str) -> dict[str, Any]:
    """Return the protocol matching a cognitive goal alias, or HTTP 404."""
    protocol = theta_gamma_service.get_protocol_for_goal(target)
    if protocol is None:
        raise HTTPException(
            status_code=404,
            detail=(
                f"No protocol found for goal. Valid targets: {[t.value for t in CognitiveTarget]}"
            ),
        )
    return protocol


@theta_gamma_router.post("/personalize", summary="Personalise protocol for IAF")
async def personalise_theta_gamma_protocol(
    request: ThetaGammaTargetRequest, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Personalise a target protocol's frequencies for the caller's IAF."""
    try:
        target = CognitiveTarget(request.target)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid target. Valid targets: {[t.value for t in CognitiveTarget]}",
        ) from exc
    require_biometric_choice(user_id)
    return theta_gamma_service.personalise_for_iaf(target, request.iaf_hz)


@theta_gamma_router.post("/session/start", summary="Start theta-gamma session")
async def start_theta_gamma_session(
    request: ThetaGammaTargetRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Start an owner-scoped theta-gamma session for the authenticated caller."""
    try:
        target = CognitiveTarget(request.target)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid target. Valid targets: {[t.value for t in CognitiveTarget]}",
        ) from exc
    try:
        with score_write(user_id, True):
            return theta_gamma_service.start_session(target, request.iaf_hz, owner_id=user_id)
    except SessionCapacityError as exc:
        raise HTTPException(
            status_code=429,
            detail="Active session capacity reached",
        ) from exc


@theta_gamma_router.post("/session/state", summary="Get current session state")
async def get_theta_gamma_session_state(
    request: ThetaGammaStateRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return current phase and parameters for a caller-owned session, or HTTP 404."""
    result = theta_gamma_service.get_session_state(
        request.session_id,
        request.elapsed_seconds,
        owner_id=user_id,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return result


@theta_gamma_router.post("/session/adjust", summary="Adjust coupling strength")
async def adjust_theta_gamma_coupling(
    request: ThetaGammaAdjustRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Adjust coupling strength on a caller-owned session, or return HTTP 404."""
    new_strength = theta_gamma_service.manager.adjust_coupling_strength(
        request.session_id,
        request.delta,
        owner_id=user_id,
    )
    if new_strength is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return {
        "session_id": request.session_id,
        "new_coupling_strength": new_strength,
        "adjustment": request.delta,
    }


@theta_gamma_router.post("/session/{session_id}/end", summary="End theta-gamma session")
async def end_theta_gamma_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Complete a caller-owned session and return its summary, or HTTP 404."""
    summary = theta_gamma_service.end_session(session_id, owner_id=user_id)
    if summary is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return summary


@theta_gamma_router.get("/coupling-modes", summary="Get coupling mode info")
async def get_coupling_modes() -> dict[str, Any]:
    """Return reference metadata for all supported cross-frequency coupling modes."""
    return {
        "modes": [
            {
                "mode": mode.value,
                "info": get_coupling_info(mode.value),
            }
            for mode in CouplingMode
        ],
    }


@theta_gamma_router.get("/cognitive-targets", summary="Get cognitive target info")
async def get_cognitive_targets() -> dict[str, Any]:
    """Return reference metadata for all defined cognitive targets."""
    return {
        "targets": [
            {
                "target": target.value,
                "info": get_cognitive_target_info(target.value),
            }
            for target in CognitiveTarget
        ],
    }


@theta_gamma_router.get("/calculate-gamma", summary="Calculate optimal gamma frequency")
async def calc_optimal_gamma(
    theta_freq: float = Query(
        ..., ge=4.0, le=8.0, allow_inf_nan=False, description="Theta frequency in Hz"
    ),
    items: int = Query(7, ge=3, le=12, description="Number of memory items"),
) -> dict[str, Any]:
    """Calculate the optimal nested gamma frequency for a theta rhythm and item count."""
    gamma = calculate_optimal_gamma(theta_freq, items)
    return {
        "theta_frequency": theta_freq,
        "memory_items": items,
        "optimal_gamma": gamma,
        "gamma_to_theta_ratio": round(gamma / theta_freq, 1),
        "explanation": (
            f"For {items} items in working memory, gamma at {gamma:.1f} Hz allows "
            f"{items} gamma cycles per theta cycle."
        ),
    }
