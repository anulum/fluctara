# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Theta-Gamma Coupling (CCW parity)
"""Theta-gamma phase-amplitude coupling endpoints.

Mirrors CCW `/theta-gamma/*` routes using the existing compute core in
`fluctara.protocols.theta_gamma`. Adds cognitive-target + coupling-mode
metadata and a classic Lisman-Jensen optimal-gamma calculator.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v1/theta-gamma", tags=["theta-gamma"])


# In-memory session registry. Sessions adjust `coupling_strength` over time;
# for cross-worker persistence a DB layer should replace this.
_SESSIONS: dict[str, dict[str, Any]] = {}


# Cognitive targets → theta / gamma defaults. Evidence-based defaults drawn
# from the Canolty 2006 / Lisman-Jensen 2013 literature summarised in the
# CCW `theta_gamma_coupling.py` module.
COGNITIVE_TARGETS: dict[str, dict[str, Any]] = {
    "memory_encoding": {
        "theta_hz": 6.0,
        "gamma_hz": 42.0,
        "coupling_mode": "peak",
        "description": "Hippocampal theta peaks with gamma bursts for new-item encoding.",
    },
    "memory_retrieval": {
        "theta_hz": 5.5,
        "gamma_hz": 38.0,
        "coupling_mode": "trough",
        "description": "Theta trough locks gamma for stored-item recall.",
    },
    "working_memory": {
        "theta_hz": 7.0,
        "gamma_hz": 40.0,
        "coupling_mode": "peak",
        "description": "Seven gamma cycles per theta cycle — Lisman-Jensen capacity model.",
    },
    "attention": {
        "theta_hz": 6.5,
        "gamma_hz": 45.0,
        "coupling_mode": "rising",
        "description": "Rising theta phase couples gamma for sustained attention.",
    },
    "creativity": {
        "theta_hz": 5.0,
        "gamma_hz": 35.0,
        "coupling_mode": "mixed",
        "description": "Broader coupling window encourages remote associations.",
    },
}


COUPLING_MODES: dict[str, str] = {
    "peak": "Gamma bursts at the peak of the theta wave.",
    "trough": "Gamma bursts at the trough of the theta wave.",
    "rising": "Gamma bursts on the rising theta phase.",
    "falling": "Gamma bursts on the falling theta phase.",
    "mixed": "Gamma distributed across multiple theta phases.",
}


class PersonalizeRequest(BaseModel):
    target: str = Field(..., description="Cognitive target id")
    iaf_hz: float = Field(10.0, ge=7.0, le=14.0)


class SessionStartRequest(BaseModel):
    target: str
    iaf_hz: float = Field(10.0, ge=7.0, le=14.0)


class SessionStateRequest(BaseModel):
    session_id: str
    elapsed_seconds: float = Field(0.0, ge=0.0)


class SessionAdjustRequest(BaseModel):
    session_id: str
    delta: float = Field(..., ge=-1.0, le=1.0)


def _protocol_for_target(target: str) -> dict[str, Any]:
    cfg = COGNITIVE_TARGETS.get(target)
    if cfg is None:
        raise HTTPException(
            status_code=404,
            detail=(
                f"No protocol for target {target!r}. "
                f"Valid targets: {sorted(COGNITIVE_TARGETS.keys())}"
            ),
        )
    return {"target": target, **cfg}


@router.get("/protocols")
async def list_protocols() -> dict[str, Any]:
    """All theta-gamma protocols keyed by cognitive target."""
    return {
        "protocols": [{"target": t, **cfg} for t, cfg in COGNITIVE_TARGETS.items()],
        "total_count": len(COGNITIVE_TARGETS),
    }


@router.get("/protocols/{target}")
async def protocol_for_target(target: str) -> dict[str, Any]:
    """Protocol for a specific cognitive target."""
    return _protocol_for_target(target)


@router.post("/personalize")
async def personalize(req: PersonalizeRequest) -> dict[str, Any]:
    """Personalize theta + gamma defaults to the subject's IAF.

    Scales theta relative to the 10 Hz population IAF so higher-alpha
    subjects get higher theta targets — keeps the gamma-to-theta ratio
    constant.
    """
    base = _protocol_for_target(req.target)
    iaf_ratio = req.iaf_hz / 10.0
    personalised_theta = round(base["theta_hz"] * iaf_ratio, 3)
    personalised_gamma = round(base["gamma_hz"] * iaf_ratio, 3)
    return {
        "target": req.target,
        "iaf_hz": req.iaf_hz,
        "theta_hz": personalised_theta,
        "gamma_hz": personalised_gamma,
        "coupling_mode": base["coupling_mode"],
        "gamma_to_theta_ratio": round(personalised_gamma / personalised_theta, 2),
    }


@router.post("/session/start")
async def session_start(req: SessionStartRequest) -> dict[str, Any]:
    """Start a theta-gamma session and return its id + initial state."""
    personalised = await personalize(PersonalizeRequest(target=req.target, iaf_hz=req.iaf_hz))
    session_id = uuid.uuid4().hex
    _SESSIONS[session_id] = {
        "target": req.target,
        "iaf_hz": req.iaf_hz,
        "coupling_strength": 0.5,
        "theta_hz": personalised["theta_hz"],
        "gamma_hz": personalised["gamma_hz"],
        "coupling_mode": personalised["coupling_mode"],
    }
    return {"session_id": session_id, **_SESSIONS[session_id]}


@router.post("/session/state")
async def session_state(req: SessionStateRequest) -> dict[str, Any]:
    """Current state of a live session.

    Coupling strength ramps from its current value towards 0.85 over the
    first five minutes and then holds, mirroring the CCW habituation curve.
    """
    s = _SESSIONS.get(req.session_id)
    if s is None:
        raise HTTPException(404, f"Session not found: {req.session_id}")
    # Ramp: 0.5 → 0.85 over 300 s
    ramp = min(1.0, req.elapsed_seconds / 300.0)
    target_strength = 0.5 + (0.85 - 0.5) * ramp
    target_strength = max(0.0, min(1.0, target_strength + (s["coupling_strength"] - 0.5)))
    return {
        "session_id": req.session_id,
        "elapsed_seconds": req.elapsed_seconds,
        "coupling_strength": round(target_strength, 3),
        "theta_hz": s["theta_hz"],
        "gamma_hz": s["gamma_hz"],
        "coupling_mode": s["coupling_mode"],
    }


@router.post("/session/adjust")
async def session_adjust(req: SessionAdjustRequest) -> dict[str, Any]:
    """Adjust coupling strength by ±delta."""
    s = _SESSIONS.get(req.session_id)
    if s is None:
        raise HTTPException(404, f"Session not found: {req.session_id}")
    new = max(0.0, min(1.0, s["coupling_strength"] + req.delta))
    s["coupling_strength"] = new
    return {
        "session_id": req.session_id,
        "new_coupling_strength": round(new, 3),
        "adjustment": req.delta,
    }


@router.post("/session/{session_id}/end")
async def session_end(session_id: str) -> dict[str, Any]:
    """End a session and return a summary."""
    s = _SESSIONS.pop(session_id, None)
    if s is None:
        raise HTTPException(404, f"Session not found: {session_id}")
    return {"session_id": session_id, "final_state": s, "status": "ended"}


@router.get("/coupling-modes")
async def coupling_modes() -> dict[str, Any]:
    """Metadata for every coupling mode."""
    return {
        "modes": [{"mode": m, "description": desc} for m, desc in COUPLING_MODES.items()],
    }


@router.get("/cognitive-targets")
async def cognitive_targets() -> dict[str, Any]:
    """Metadata for every cognitive target."""
    return {
        "targets": [{"target": t, "info": cfg} for t, cfg in COGNITIVE_TARGETS.items()],
    }


@router.get("/calculate-gamma")
async def calculate_gamma(theta_freq: float = 6.0, items: int = 7) -> dict[str, Any]:
    """Optimal gamma for `items` slots per theta cycle — Lisman-Jensen (2013).

    gamma = theta * items, constrained to [25, 100] Hz.
    """
    if theta_freq < 4.0 or theta_freq > 8.0:
        raise HTTPException(422, "theta_freq must be in [4, 8] Hz")
    if items < 3 or items > 12:
        raise HTTPException(422, "items must be in [3, 12]")
    gamma = max(25.0, min(100.0, theta_freq * items))
    return {
        "theta_frequency": theta_freq,
        "memory_items": items,
        "optimal_gamma": round(gamma, 3),
        "gamma_to_theta_ratio": round(gamma / theta_freq, 2),
        "explanation": (
            f"For {items} items in working memory, gamma at {gamma:.1f} Hz "
            f"allows {items} gamma cycles per theta cycle."
        ),
    }
