# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SCPN Live Bridge Standalone Compatibility (Batch E Phase 1)
"""Standalone-compatible /api/v3/scpn/* live-bridge routes.

Mirrors the contract surface of CCW Standalone `scpn_live_bridge.py` —
the four REST endpoints that drive the UPDE solver and expose its
state to clients. The existing fluctara `/api/v1/scpn/*` routes remain
unchanged; this module is a sibling at `/api/v3/scpn/*`.

Runtime engine selection:
- If `SCPN_CODEBASE_PATH` is set, these routes use
  `optimizations.vectorized_upde.VectorizedUPDESolver` from that codebase,
  matching CCW Standalone's Python fallback bridge semantics.
- If `SCPN_CODEBASE_PATH` is absent, the routes retain a deterministic local
  fallback so development/test clients can exercise the contract explicitly
  without pretending physical UPDE parity.
- In-memory state is protected with `threading.RLock`; it resets on restart.
- WebSocket `/ws/scpn/stream` is NOT included — REST endpoints only.
"""

from __future__ import annotations

import logging
import math
import os
from threading import RLock
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.scpn.solver_adapter import (
    SCPN_ENGINE_UNAVAILABLE,
    SCPNSolverAdapter,
    load_scpn_solver_adapter,
)

router = APIRouter(prefix="/api/v3/scpn", tags=["scpn-bridge"])
logger = logging.getLogger(__name__)


# -----------------------------------------------------------------------------
# Request / response models — match standalone scpn_live_bridge.py
# -----------------------------------------------------------------------------


class InitRequest(BaseModel):
    """Initialisation parameters for the caller's 16-layer SCPN compatibility solver."""

    model_config = ConfigDict(allow_inf_nan=False)
    dt: float = Field(default=0.01, gt=0.0, le=0.1)
    field_pressure: float = Field(default=0.1, ge=0.0, le=10.0)
    noise_amplitude: float = Field(default=0.05, ge=0.0, le=1.0)
    initial_phases: list[float] | None = Field(default=None)


class EvolveRequest(BaseModel):
    """Step count and integration method for advancing the caller's solver."""

    n_steps: int = Field(default=100, ge=1, le=10000)
    method: Literal["euler", "rk4"] = Field(default="rk4")


class StateResponse(BaseModel):
    """Snapshot of solver time, layer phases, global coherence, and audio parameters."""

    time: float
    phases: list[float]
    R_global: float
    is_theurgic: bool
    audio_params: dict[str, Any]
    layer_coherences: list[float]


# -----------------------------------------------------------------------------
# In-memory bridge state — closed-form deterministic UPDE shim
# -----------------------------------------------------------------------------

_LOCK = RLock()
_N_LAYERS = 16
_DEFAULT_PHASES = [round(2.0 * math.pi * i / _N_LAYERS, 6) for i in range(_N_LAYERS)]


def _new_state() -> dict[str, Any]:
    return {
        "dt": 0.01,
        "field_pressure": 0.1,
        "noise_amplitude": 0.05,
        "step_count": 0,
        "phases": list(_DEFAULT_PHASES),
    }


# The live-bridge solver is per-caller interactive state (each account inits its
# own phases and evolves its own trajectory) behind the global AuthMiddleware, so
# the deterministic fallback state and the live-engine instance are keyed by
# user_id: one account can neither read nor advance nor reset another's solver.
_states: dict[str, dict[str, Any]] = {}
_live_engines: dict[str, SCPNSolverAdapter] = {}
_live_engine_source: str | None = None


def _state_for(user_id: str) -> dict[str, Any]:
    with _LOCK:
        return _states.setdefault(user_id, _new_state())


def _r_global(phases: list[float]) -> float:
    """Kuramoto order parameter R = |mean(exp(i·θ))|.

    Caller invariant: `phases` is always non-empty (16 elements,
    enforced at init time via _DEFAULT_PHASES or validated input).
    """
    n = len(phases)
    cx = sum(math.cos(p) for p in phases) / n
    sx = sum(math.sin(p) for p in phases) / n
    return round(math.sqrt(cx * cx + sx * sx), 4)


def _layer_coherences(phases: list[float]) -> list[float]:
    """Per-layer coherence as |cos(phase - mean_phase)|.

    Caller invariant: `phases` is always non-empty (see _r_global).
    """
    mean = sum(phases) / len(phases)
    return [round(abs(math.cos(p - mean)), 4) for p in phases]


def _brainwave_band(beat_hz: float) -> str:
    if beat_hz < 4.0:
        return "delta"
    if beat_hz < 8.0:
        return "theta"
    if beat_hz < 12.0:
        return "alpha"
    if beat_hz < 30.0:
        return "beta"
    return "gamma"


def _audio_params(
    r_global: float,
    step_count: int,
    layer_coherences: list[float],
) -> dict[str, Any]:
    entrainment_intensity = round(r_global, 4)
    beat_hz = round(0.5 + r_global * 39.5, 3)
    layer_4_coherence = layer_coherences[3] if len(layer_coherences) > 3 else 0.0
    pulse_hz = round(1.0 + 19.0 * layer_4_coherence, 3)
    theurgic_mode = r_global >= 0.85
    return {
        "R_global": entrainment_intensity,
        "entrainment_intensity": entrainment_intensity,
        "beat_hz": beat_hz,
        "pulse_hz": pulse_hz,
        "brainwave_band": _brainwave_band(beat_hz),
        "master_intensity": entrainment_intensity,
        "binaural_beat_hz": beat_hz,
        "isochronic_pulse_hz": pulse_hz,
        "spatial_angle_deg": round((step_count * 3.6) % 360.0, 2),
        "preset": "deep_focus" if r_global >= 0.6 else "relaxed",
        "theurgic_mode": theurgic_mode,
    }


def _build_state_response(state: dict[str, Any]) -> StateResponse:
    phases = list(state["phases"])
    r = _r_global(phases)
    layer_coherences = _layer_coherences(phases)
    audio = _audio_params(r, state["step_count"], layer_coherences)
    return StateResponse(
        time=round(state["step_count"] * state["dt"], 4),
        phases=[round(p, 6) for p in phases],
        R_global=r,
        is_theurgic=audio["theurgic_mode"],
        audio_params=audio,
        layer_coherences=layer_coherences,
    )


def _get_live_engine(user_id: str) -> SCPNSolverAdapter | None:
    codebase_path = os.environ.get("SCPN_CODEBASE_PATH")
    if not codebase_path:
        return None

    global _live_engine_source
    with _LOCK:
        if _live_engine_source != codebase_path:
            # The operator repointed SCPN_CODEBASE_PATH — every cached per-user
            # engine was loaded from the old codebase and is now stale.
            _live_engines.clear()
            _live_engine_source = codebase_path
        existing = _live_engines.get(user_id)
        if existing is not None:
            return existing
        try:
            engine = load_scpn_solver_adapter(codebase_path)
        except RuntimeError as exc:
            # The loader names codebase paths and missing packages: log, answer a fixed sentence.
            logger.warning("SCPN live engine unavailable: %s", exc)
            raise HTTPException(status_code=503, detail=SCPN_ENGINE_UNAVAILABLE) from exc
        _live_engines[user_id] = engine
        return engine


def _state_response_from_live(payload: dict[str, Any]) -> StateResponse:
    audio = dict(payload["audio_params"])
    audio.setdefault("master_intensity", audio.get("entrainment_intensity"))
    audio.setdefault("binaural_beat_hz", audio.get("beat_hz"))
    audio.setdefault("isochronic_pulse_hz", audio.get("pulse_hz"))
    audio.setdefault("theurgic_mode", payload["is_theurgic"])
    return StateResponse.model_validate({**payload, "audio_params": audio})


def _evolve_phases(state: dict[str, Any], n_steps: int) -> None:
    """Advance phases in closed form for ``n_steps`` intervals.

    Each layer rotates at its index-weighted intrinsic frequency modulated by
    field pressure.
    """
    dt = state["dt"]
    field = state["field_pressure"]
    new_phases: list[float] = []
    for i, p in enumerate(state["phases"]):
        omega = 0.1 + 0.05 * i
        delta = (omega + field * 0.1) * dt * n_steps
        new_phases.append((p + delta) % (2.0 * math.pi))
    state["phases"] = new_phases
    state["step_count"] += n_steps


# -----------------------------------------------------------------------------
# Routes
# -----------------------------------------------------------------------------


@router.post("/init")
def init_solver(
    request: InitRequest, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Initialise or reset the caller's per-account SCPN compatibility solver."""
    if request.initial_phases is not None and len(request.initial_phases) != _N_LAYERS:
        raise HTTPException(400, "initial_phases must have exactly 16 values")
    with _LOCK:
        live_engine = _get_live_engine(user_id)
        if live_engine is not None:
            state = _state_response_from_live(
                live_engine.initialise(
                    dt=request.dt,
                    field_pressure=request.field_pressure,
                    noise_amplitude=request.noise_amplitude,
                    initial_phases=request.initial_phases,
                )
            )
            return {"success": True, "state": state.model_dump()}

        own = _state_for(user_id)
        own["dt"] = request.dt
        own["field_pressure"] = request.field_pressure
        own["noise_amplitude"] = request.noise_amplitude
        own["step_count"] = 0
        own["phases"] = (
            list(request.initial_phases)
            if request.initial_phases is not None
            else list(_DEFAULT_PHASES)
        )
        state = _build_state_response(own)
    return {"success": True, "state": state.model_dump()}


@router.post("/evolve", response_model=StateResponse)
def evolve_solver(
    request: EvolveRequest, user_id: str = Depends(get_current_user_id)
) -> StateResponse:
    """Advance the caller's SCPN compatibility solver by the requested step count."""
    with _LOCK:
        live_engine = _get_live_engine(user_id)
        if live_engine is not None:
            return _state_response_from_live(
                live_engine.evolve(n_steps=request.n_steps, method=request.method)
            )
        own = _state_for(user_id)
        _evolve_phases(own, request.n_steps)
        return _build_state_response(own)


@router.post("/step", response_model=StateResponse)
def step_solver(
    request: EvolveRequest, user_id: str = Depends(get_current_user_id)
) -> StateResponse:
    """Alias for /evolve — backwards compatibility per standalone."""
    with _LOCK:
        live_engine = _get_live_engine(user_id)
        if live_engine is not None:
            return _state_response_from_live(
                live_engine.evolve(n_steps=request.n_steps, method=request.method)
            )
        own = _state_for(user_id)
        _evolve_phases(own, request.n_steps)
        return _build_state_response(own)


@router.get("/state", response_model=StateResponse)
def get_solver_state(user_id: str = Depends(get_current_user_id)) -> StateResponse:
    """Return the current state of the caller's SCPN compatibility solver."""
    with _LOCK:
        live_engine = _get_live_engine(user_id)
        if live_engine is not None:
            return _state_response_from_live(live_engine.get_state())
        return _build_state_response(_state_for(user_id))


def erase_user_data(user_id: str) -> int:
    """Erase ``user_id``'s process-memory SCPN compat solver state and live engine."""
    removed = 0
    with _LOCK:
        if _states.pop(user_id, None) is not None:
            removed += 1
        if _live_engines.pop(user_id, None) is not None:
            removed += 1
    return removed
