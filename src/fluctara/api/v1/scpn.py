# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Scpn
"""REST routes for the SCPN live bridge, frequency catalogues, and
layer-band lookups (UPDE + SEC + L16)."""

from __future__ import annotations

import logging
import math
import os
from dataclasses import asdict
from typing import Any, TypeGuard

from fastapi import APIRouter, HTTPException

from fluctara.protocols.schumann import SCHUMANN_FUNDAMENTAL_HZ, SCHUMANN_HARMONICS_HZ
from fluctara.scpn.bridge import (
    _HAS_RUST,
    SCPNBridge,
    StochasticSCPNBridge,
    classify_brainwave_band,
)
from fluctara.scpn.knowledge import KnowledgeStore
from fluctara.scpn.solver_adapter import (
    SCPN_ENGINE_UNAVAILABLE,
    SCPNSolverAdapter,
    load_scpn_solver_adapter,
)

router = APIRouter(prefix="/api/v1/scpn", tags=["scpn"])
logger = logging.getLogger(__name__)

_bridge: SCPNBridge | StochasticSCPNBridge | SCPNSolverAdapter | None = None
_bridge_source: str | None = None

_SOLFEGGIO_FREQUENCIES: tuple[float, ...] = (
    174.0,
    285.0,
    396.0,
    417.0,
    528.0,
    639.0,
    741.0,
    852.0,
    963.0,
)

_SCHUMANN_HARMONICS: tuple[float, ...] = SCHUMANN_HARMONICS_HZ
_SCHUMANN_FUNDAMENTAL_HZ = SCHUMANN_FUNDAMENTAL_HZ


def _get_bridge() -> SCPNBridge | StochasticSCPNBridge | SCPNSolverAdapter:
    global _bridge, _bridge_source
    if _bridge is None:
        if _HAS_RUST:
            _bridge = SCPNBridge()
            _bridge_source = "rust"
            return _bridge

        codebase_path = os.environ.get("SCPN_CODEBASE_PATH")
        if not codebase_path:
            # Build steps and settings are operator facts: log them, answer a fixed sentence.
            logger.warning(
                "SCPN engine unavailable: build fluctara_engine or set SCPN_CODEBASE_PATH"
            )
            raise HTTPException(status_code=503, detail=SCPN_ENGINE_UNAVAILABLE)
        try:
            _bridge = load_scpn_solver_adapter(codebase_path)
        except RuntimeError as exc:
            logger.warning("SCPN engine unavailable: %s", exc)
            raise HTTPException(status_code=503, detail=SCPN_ENGINE_UNAVAILABLE) from exc
        _bridge_source = f"python:{codebase_path}"
    return _bridge


def _python_snapshot(state: dict[str, Any], step_count: int) -> dict[str, Any]:
    return {
        "theta": state["phases"],
        "t": state["time"],
        "r_global": state["R_global"],
        "step_count": step_count,
    }


def _is_python_live_engine(bridge: object) -> TypeGuard[SCPNSolverAdapter]:
    return isinstance(bridge, SCPNSolverAdapter) or (
        not isinstance(bridge, SCPNBridge | StochasticSCPNBridge)
        and hasattr(bridge, "initialise")
        and hasattr(bridge, "evolve")
        and hasattr(bridge, "get_state")
        and hasattr(bridge, "step_count")
    )


@router.post("/init")
async def scpn_init(
    dt: float = 0.01,
    field_pressure: float = 0.1,
    noise_amplitude: float = 0.05,
) -> Any:
    global _bridge, _bridge_source
    if _HAS_RUST:
        _bridge = SCPNBridge(
            dt=dt,
            field_pressure=field_pressure,
            noise_amplitude=noise_amplitude,
        )
        _bridge_source = "rust"
        return {"status": "initialized", "has_rust": True, "backend": "rust"}

    _bridge = None
    _bridge_source = None
    b = _get_bridge()
    if not _is_python_live_engine(b):
        raise HTTPException(status_code=500, detail="Unexpected SCPN bridge backend")
    b.initialise(
        dt=dt,
        field_pressure=field_pressure,
        noise_amplitude=noise_amplitude,
        initial_phases=None,
    )
    return {
        "status": "initialized",
        "has_rust": False,
        "backend": "python-scpn-codebase",
    }


@router.post("/step")
async def scpn_step(n_steps: int = 1) -> Any:
    b = _get_bridge()
    if _is_python_live_engine(b):
        state = b.evolve(n_steps=n_steps, method="rk4")
        return {
            "snapshot": _python_snapshot(state, b.step_count),
            "audio_mapping": state["audio_params"],
        }
    if isinstance(b, SCPNBridge | StochasticSCPNBridge):
        snap = b.step(n_steps)
        result: dict[str, Any] = {"snapshot": asdict(snap)}
        if isinstance(b, SCPNBridge):
            result["audio_mapping"] = b.audio_mapping()
        return result
    raise HTTPException(status_code=500, detail="Unexpected SCPN bridge backend")


@router.get("/state")
async def scpn_state() -> Any:
    b = _get_bridge()
    if _is_python_live_engine(b):
        state = b.get_state()
        return {
            "theta": state["phases"],
            "r_global": state["R_global"],
            "step_count": b.step_count,
        }
    if isinstance(b, SCPNBridge | StochasticSCPNBridge):
        return {
            "theta": b.theta,
            "r_global": b.r_global,
            "step_count": b.step_count,
        }
    raise HTTPException(status_code=500, detail="Unexpected SCPN bridge backend")


@router.get("/audio")
async def scpn_audio() -> Any:
    b = _get_bridge()
    if _is_python_live_engine(b):
        return b.get_state()["audio_params"]
    if not isinstance(b, SCPNBridge):
        return {"error": "audio_mapping not available for stochastic bridge"}
    return b.audio_mapping()


@router.get("/sec")
async def scpn_sec(dt: float = 0.01) -> Any:
    b = _get_bridge()
    if _is_python_live_engine(b):
        raise HTTPException(
            status_code=501,
            detail="SEC not available for Python SCPN live engine",
        )
    if not isinstance(b, SCPNBridge):
        return {"error": "SEC not available for stochastic bridge"}
    sec = b.evaluate_sec(dt)
    return asdict(sec)


@router.post("/reset")
async def scpn_reset() -> Any:
    global _bridge
    if _bridge is not None and _is_python_live_engine(_bridge):
        _bridge.initialise(
            dt=_bridge.dt,
            field_pressure=_bridge.field_pressure,
            noise_amplitude=_bridge.noise_amplitude,
            initial_phases=None,
        )
    elif _bridge is not None and hasattr(_bridge, "reset"):
        _bridge.reset()
    return {"status": "reset"}


_store: KnowledgeStore | None = None


def _get_store() -> KnowledgeStore:
    global _store
    if _store is None:
        _store = KnowledgeStore()
    return _store


@router.get("/knowledge/search")
async def search_knowledge(query: str) -> Any:
    s = _get_store()
    return {"query": query, "result": s.retrieve(query)}


@router.post("/knowledge/sync")
async def sync_knowledge() -> Any:
    s = _get_store()
    count = s.load_from_catalogue()
    return {"status": "synced", "parameters_loaded": count}


@router.get("/solfeggio-frequencies")
async def scpn_solfeggio_frequencies() -> Any:
    return {
        "frequencies": list(_SOLFEGGIO_FREQUENCIES),
        "count": len(_SOLFEGGIO_FREQUENCIES),
    }


@router.get("/schumann-resonance")
async def scpn_schumann_resonance() -> Any:
    return {
        "fundamental_hz": _SCHUMANN_FUNDAMENTAL_HZ,
        "harmonics": list(_SCHUMANN_HARMONICS),
        "count": len(_SCHUMANN_HARMONICS),
    }


@router.get("/layers/frequency-band")
async def scpn_layers_frequency_band() -> Any:
    from fluctara.scpn.parameters import LAYER_NAMES, OMEGA_N

    layers: list[dict[str, Any]] = []
    for index, (name, omega) in enumerate(zip(LAYER_NAMES, OMEGA_N, strict=True), start=1):
        hz = omega / (2.0 * math.pi)
        layers.append(
            {
                "layer": index,
                "name": name,
                "omega_rad_s": round(omega, 3),
                "frequency_hz": round(hz, 3),
                "band": classify_brainwave_band(hz),
            }
        )
    return {"layers": layers, "count": len(layers)}
