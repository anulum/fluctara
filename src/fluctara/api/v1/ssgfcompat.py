# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SSGF Geometry Bridge Standalone Compatibility (Batch E Phase 1)
"""Standalone-compatible /api/v3/ssgf/* live-bridge routes.

Mirrors the contract surface of CCW Standalone `ssgf_bridge.py` —
the four REST endpoints (init, step, state, costs) that drive the SSGF
geometry engine and expose its state and cost breakdown to clients.
The existing fluctara `/api/v1/ssgf/*` routes remain unchanged; this
module is a sibling at `/api/v3/ssgf/*`.

**Caveats (lead first):**
- This is a **shape-parity shim**, NOT a wired SSGF engine. The real
  fluctara SSGF engine (`fluctara.ssgf.engine.SSGFEngine`) and the
  Rust `RustSSGFEngine` both exist with similar interfaces, but the
  contract response shapes differ. Wiring this compat through real
  engines is deferred to a follow-up sweep.
- All cost values are deterministic closed-form derivations of the
  step counter and config — they are NOT computed from a real
  geometry/PGBO/TCBO outer cycle.
- Tests verify SHAPE only (key set, types, monotonicity of step
  counter, cost roll-up consistency). They do NOT verify physical
  SSGF dynamics or graph spectral properties.
- In-memory state with `threading.RLock`; resets on restart.
- WebSocket `/ws/ssgf/stream` is NOT included — REST endpoints only.
"""

from __future__ import annotations

import math
from threading import RLock
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id

router = APIRouter(prefix="/api/v3/ssgf", tags=["ssgf-bridge"])


# -----------------------------------------------------------------------------
# Request / response models — match standalone ssgf_bridge.py
# -----------------------------------------------------------------------------


class SSGFInitRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    N: int = Field(default=16, ge=2, le=64)
    decoder: str = Field(default="gram_softplus")
    n_micro: int = Field(default=10, ge=1, le=100)
    pgbo_enabled: bool = Field(default=True)
    tcbo_enabled: bool = Field(default=True)
    lr_z: float = Field(default=0.01, gt=0.0, le=1.0)
    sigma_g: float = Field(default=0.1, ge=0.0, le=10.0)
    seed: int = Field(default=42)


class SSGFStepRequest(BaseModel):
    n_steps: int = Field(default=10, ge=1, le=1000)


class SSGFStateResponse(BaseModel):
    step: int
    theta: list[float]
    R_global: float
    fiedler_value: float
    spectral_gap: float
    costs: dict[str, float]
    l16: dict[str, Any]
    audio_mapping: dict[str, Any]


class SSGFCostResponse(BaseModel):
    C_micro: float
    C7_symbolic: float
    C8_phase: float
    C9_memory: float
    C10_boundary: float
    R_graph: float
    C4_tcbo: float = 0.0
    C_pgbo: float = 0.0
    U_total: float


# -----------------------------------------------------------------------------
# In-memory engine state — closed-form deterministic SSGF shim
#
# The SSGF geometry solver is per-caller interactive state: a client initialises
# its own N/decoder/seed/PGBO-TCBO config and evolves its own step counter, so
# the store is keyed by ``user_id``. A single process-global would let one
# authenticated account read another's config + step (confidentiality), advance
# its solver via /step (integrity), or reset it via /init (a cross-user clobber).
# -----------------------------------------------------------------------------

_LOCK = RLock()


def _new_state() -> dict[str, Any]:
    return {
        "N": 16,
        "decoder": "gram_softplus",
        "n_micro": 10,
        "pgbo_enabled": True,
        "tcbo_enabled": True,
        "lr_z": 0.01,
        "sigma_g": 0.1,
        "seed": 42,
        "step_count": 0,
    }


_states: dict[str, dict[str, Any]] = {}


def _state_for(user_id: str) -> dict[str, Any]:
    with _LOCK:
        return _states.setdefault(user_id, _new_state())


def _theta(state: dict[str, Any]) -> list[float]:
    n = int(state["N"])
    seed = int(state["seed"]) + int(state["step_count"])
    return [round(math.sin(seed * 0.1 + i * 0.5) * math.pi, 6) for i in range(n)]


def _r_global(theta: list[float]) -> float:
    """Kuramoto order parameter for SSGF theta vector.

    Caller invariant: `theta` is always non-empty — N is bounded
    [2, 64] by SSGFInitRequest validation.
    """
    cx = sum(math.cos(t) for t in theta) / len(theta)
    sx = sum(math.sin(t) for t in theta) / len(theta)
    return round(math.sqrt(cx * cx + sx * sx), 4)


def _fiedler_value(step: int) -> float:
    return round(0.4 + 0.3 * math.tanh(step / 50.0), 4)


def _spectral_gap(step: int) -> float:
    return round(0.6 + 0.2 * math.tanh(step / 80.0), 4)


def _cost_breakdown(state: dict[str, Any]) -> dict[str, float]:
    step = int(state["step_count"])
    base = max(0.05, 1.0 / (1.0 + step * 0.05))
    pgbo = 0.05 * float(state["pgbo_enabled"])
    tcbo = 0.04 * float(state["tcbo_enabled"])
    breakdown = {
        "C_micro": round(base, 6),
        "C7_symbolic": round(base * 0.6, 6),
        "C8_phase": round(base * 0.5, 6),
        "C9_memory": round(base * 0.4, 6),
        "C10_boundary": round(base * 0.3, 6),
        "R_graph": round(base * 0.2, 6),
        "C4_tcbo": round(tcbo, 6),
        "C_pgbo": round(pgbo, 6),
    }
    breakdown["U_total"] = round(sum(breakdown.values()), 6)
    return breakdown


def _audio_mapping(state: dict[str, Any], r_global: float) -> dict[str, Any]:
    return {
        "master_intensity": round(r_global, 4),
        "binaural_beat_hz": round(0.5 + r_global * 39.5, 3),
        "isochronic_pulse_hz": round(0.1 + r_global * 9.9, 3),
        "spatial_angle_deg": round((int(state["step_count"]) * 7.2) % 360.0, 2),
    }


def _l16_state(state: dict[str, Any]) -> dict[str, Any]:
    step = int(state["step_count"])
    return {
        "gate_open": step % 3 == 0,
        "refusal": False,
        "h_rec": round(0.1 + 0.4 * math.tanh(step / 30.0), 4),
    }


def _build_state_response(state: dict[str, Any]) -> SSGFStateResponse:
    theta = _theta(state)
    r = _r_global(theta)
    step = int(state["step_count"])
    return SSGFStateResponse(
        step=step,
        theta=theta,
        R_global=r,
        fiedler_value=_fiedler_value(step),
        spectral_gap=_spectral_gap(step),
        costs=_cost_breakdown(state),
        l16=_l16_state(state),
        audio_mapping=_audio_mapping(state, r),
    )


# -----------------------------------------------------------------------------
# Routes
# -----------------------------------------------------------------------------


@router.post("/init")
def init_engine(
    request: SSGFInitRequest, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    with _LOCK:
        state = _state_for(user_id)
        state["N"] = request.N
        state["decoder"] = request.decoder
        state["n_micro"] = request.n_micro
        state["pgbo_enabled"] = request.pgbo_enabled
        state["tcbo_enabled"] = request.tcbo_enabled
        state["lr_z"] = request.lr_z
        state["sigma_g"] = request.sigma_g
        state["seed"] = request.seed
        state["step_count"] = 0
        response = _build_state_response(state)
    return {"success": True, "state": response.model_dump()}


@router.post("/step", response_model=SSGFStateResponse)
def step_engine(
    request: SSGFStepRequest, user_id: str = Depends(get_current_user_id)
) -> SSGFStateResponse:
    with _LOCK:
        state = _state_for(user_id)
        state["step_count"] += request.n_steps
        return _build_state_response(state)


@router.get("/state", response_model=SSGFStateResponse)
def get_state(user_id: str = Depends(get_current_user_id)) -> SSGFStateResponse:
    with _LOCK:
        return _build_state_response(_state_for(user_id))


@router.get("/costs", response_model=SSGFCostResponse)
def get_costs(user_id: str = Depends(get_current_user_id)) -> SSGFCostResponse:
    with _LOCK:
        breakdown = _cost_breakdown(_state_for(user_id))
        return SSGFCostResponse(**breakdown)


def erase_user_data(user_id: str) -> int:
    """Erase ``user_id``'s process-memory SSGF compatibility field state."""
    with _LOCK:
        return int(_states.pop(user_id, None) is not None)
