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

**Caveats (lead first):**
- This is a **shape-parity shim**, NOT a wired SCPN engine. The real
  fluctara SCPN bridge lives in `fluctara.scpn.bridge.SCPNBridge` and
  exposes a different method surface (`step` not `evolve`,
  `UPDESnapshot` dataclass not `StateResponse` pydantic). Wiring this
  compat through the real engine is deferred to a follow-up sweep.
- `/evolve`, `/step`, and `/state` return deterministic closed-form
  values seeded from the in-memory step counter so clients can drive
  state machines without crashing.
- Tests verify SHAPE only (key set, types, monotonicity of step
  counter). They do NOT verify physical UPDE dynamics.
- In-memory state with `threading.RLock`; resets on restart.
- WebSocket `/ws/scpn/stream` is NOT included — REST endpoints only.
"""

from __future__ import annotations

import math
from threading import RLock
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v3/scpn", tags=["scpn-bridge"])


# -----------------------------------------------------------------------------
# Request / response models — match standalone scpn_live_bridge.py
# -----------------------------------------------------------------------------


class InitRequest(BaseModel):
    dt: float = Field(default=0.01, gt=0.0, le=0.1)
    field_pressure: float = Field(default=0.1, ge=0.0, le=10.0)
    noise_amplitude: float = Field(default=0.05, ge=0.0, le=1.0)
    initial_phases: list[float] | None = Field(default=None)


class EvolveRequest(BaseModel):
    n_steps: int = Field(default=100, ge=1, le=10000)
    method: Literal["euler", "rk4"] = Field(default="rk4")


class StateResponse(BaseModel):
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
_state: dict[str, Any] = {
    "dt": 0.01,
    "field_pressure": 0.1,
    "noise_amplitude": 0.05,
    "step_count": 0,
    "phases": list(_DEFAULT_PHASES),
}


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


def _audio_params(r_global: float, step_count: int) -> dict[str, Any]:
    binaural = round(0.5 + r_global * 39.5, 3)
    return {
        "master_intensity": round(r_global, 4),
        "binaural_beat_hz": binaural,
        "isochronic_pulse_hz": round(0.1 + r_global * 9.9, 3),
        "spatial_angle_deg": round((step_count * 3.6) % 360.0, 2),
        "preset": "deep_focus" if r_global >= 0.6 else "relaxed",
        "theurgic_mode": r_global >= 0.85,
    }


def _build_state_response() -> StateResponse:
    phases = list(_state["phases"])
    r = _r_global(phases)
    audio = _audio_params(r, _state["step_count"])
    return StateResponse(
        time=round(_state["step_count"] * _state["dt"], 4),
        phases=[round(p, 6) for p in phases],
        R_global=r,
        is_theurgic=audio["theurgic_mode"],
        audio_params=audio,
        layer_coherences=_layer_coherences(phases),
    )


def _evolve_phases(n_steps: int) -> None:
    """Closed-form phase evolution: each layer rotates at its intrinsic
    frequency proportional to its index, modulated by field pressure."""
    dt = _state["dt"]
    field = _state["field_pressure"]
    new_phases: list[float] = []
    for i, p in enumerate(_state["phases"]):
        omega = 0.1 + 0.05 * i
        delta = (omega + field * 0.1) * dt * n_steps
        new_phases.append((p + delta) % (2.0 * math.pi))
    _state["phases"] = new_phases
    _state["step_count"] += n_steps


# -----------------------------------------------------------------------------
# Routes
# -----------------------------------------------------------------------------


@router.post("/init")
def init_solver(request: InitRequest) -> dict[str, Any]:
    if request.initial_phases is not None and len(request.initial_phases) != _N_LAYERS:
        raise HTTPException(400, "initial_phases must have exactly 16 values")
    with _LOCK:
        _state["dt"] = request.dt
        _state["field_pressure"] = request.field_pressure
        _state["noise_amplitude"] = request.noise_amplitude
        _state["step_count"] = 0
        _state["phases"] = (
            list(request.initial_phases)
            if request.initial_phases is not None
            else list(_DEFAULT_PHASES)
        )
        state = _build_state_response()
    return {"success": True, "state": state.model_dump()}


@router.post("/evolve", response_model=StateResponse)
def evolve_solver(request: EvolveRequest) -> StateResponse:
    with _LOCK:
        _evolve_phases(request.n_steps)
        return _build_state_response()


@router.post("/step", response_model=StateResponse)
def step_solver(request: EvolveRequest) -> StateResponse:
    """Alias for /evolve — backwards compatibility per standalone."""
    with _LOCK:
        _evolve_phases(request.n_steps)
        return _build_state_response()


@router.get("/state", response_model=StateResponse)
def get_solver_state() -> StateResponse:
    with _LOCK:
        return _build_state_response()
