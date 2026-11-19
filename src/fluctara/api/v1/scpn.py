# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Scpn
"""REST routes for the SCPN live bridge, compiled Kuramoto-Sakaguchi-PRC programs,
frequency catalogues, and layer-band lookups (UPDE + CompiledKuramotoV1 + SEC)."""

from __future__ import annotations

import logging
import math
import os
from dataclasses import asdict
from typing import Any, Literal, TypeGuard

from fastapi import APIRouter, Body, HTTPException
from pydantic import BaseModel, ConfigDict

from fluctara.protocols.schumann import SCHUMANN_FUNDAMENTAL_HZ, SCHUMANN_HARMONICS_HZ
from fluctara.scpn.bridge import (
    _HAS_RUST,
    CompiledKuramotoBridge,
    SCPNBridge,
    StochasticSCPNBridge,
    classify_brainwave_band,
)
from fluctara.scpn.knowledge import KnowledgeStore
from fluctara.scpn.kuramoto_compiler import (
    CalibrationInput,
    CompiledKuramotoRefusalError,
    EmpiricalConnectivitySummary,
    EstimatorLiteral,
    KuramotoProtocolCompiler,
    ObjectiveLiteral,
)
from fluctara.scpn.solver_adapter import (
    SCPN_ENGINE_UNAVAILABLE,
    SCPNSolverAdapter,
    load_scpn_solver_adapter,
)

router = APIRouter(prefix="/api/v1/scpn", tags=["scpn"])
logger = logging.getLogger(__name__)

_AnyBridge = SCPNBridge | StochasticSCPNBridge | CompiledKuramotoBridge | SCPNSolverAdapter
_bridge: _AnyBridge | None = None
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


class CompileKuramotoRequest(BaseModel):
    """Request payload for ``POST /api/v1/scpn/compile``."""

    model_config = ConfigDict(extra="forbid")

    objective: ObjectiveLiteral = "phase_synchronisation"
    dt_s: float = 0.001
    seed: int = 42
    structural_gain: float = 1.2
    empirical_gain: float = 2.0
    noise_sigma: float = 0.20
    phase_frustration_rad: float = 0.05
    axon_velocity_m_s: float = 7.5
    stimulus_drive: float = 0.65
    stimulus_gain_rad_s: float = 3.5
    iaf_hz: float | None = None
    smr_hz: float | None = None
    gamma_hz: float | None = None
    respiratory_resonance_hz: float | None = None
    resting_heart_rate_hz: float | None = None
    left_ear_sl_gain: float = 1.0
    right_ear_sl_gain: float = 1.0
    cluster_focus_hz: float | None = None
    calibrated_from_measurement: bool = False
    empirical_estimator: EstimatorLiteral | None = None
    empirical_weights: list[list[float]] | None = None
    empirical_effective_samples: float = 0.0
    empirical_prior_pseudocount: float = 60.0
    target_indices: list[int] | None = None
    cluster_indices: list[int] | None = None
    plasticity_enabled: bool | None = None
    plasticity_eta: float = 0.5
    plasticity_decay: float = 0.35
    metastability_window: int = 64


def _get_bridge() -> _AnyBridge:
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
        not isinstance(bridge, SCPNBridge | StochasticSCPNBridge | CompiledKuramotoBridge)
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
    """Initialise the classic 16-layer UPDE solver."""
    global _bridge, _bridge_source
    if _HAS_RUST:
        try:
            _bridge = SCPNBridge(
                dt=dt,
                field_pressure=field_pressure,
                noise_amplitude=noise_amplitude,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        _bridge_source = "rust"
        return {"status": "initialized", "has_rust": True, "backend": "rust"}

    _bridge = None
    _bridge_source = None
    b = _get_bridge()
    if not _is_python_live_engine(b):
        raise HTTPException(status_code=500, detail="Unexpected SCPN bridge backend")
    try:
        b.initialise(
            dt=dt,
            field_pressure=field_pressure,
            noise_amplitude=noise_amplitude,
            initial_phases=None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {
        "status": "initialized",
        "has_rust": False,
        "backend": "python-scpn-codebase",
    }


@router.post("/compile")
async def scpn_compile(
    payload: CompileKuramotoRequest = Body(default_factory=CompileKuramotoRequest),
) -> dict[str, Any]:
    """Compile and activate a SHA-256-attested Kuramoto-Sakaguchi-PRC program."""
    global _bridge, _bridge_source
    empirical: EmpiricalConnectivitySummary | None = None
    if payload.empirical_estimator is not None or payload.empirical_weights is not None:
        if payload.empirical_estimator is None or payload.empirical_weights is None:
            raise HTTPException(
                status_code=422,
                detail="empirical_estimator and empirical_weights must be supplied together",
            )
        empirical = EmpiricalConnectivitySummary(
            estimator=payload.empirical_estimator,
            weights=payload.empirical_weights,
            effective_samples=payload.empirical_effective_samples,
            prior_pseudocount=payload.empirical_prior_pseudocount,
        )
    calibration = CalibrationInput(
        iaf_hz=payload.iaf_hz,
        smr_hz=payload.smr_hz,
        gamma_hz=payload.gamma_hz,
        respiratory_resonance_hz=payload.respiratory_resonance_hz,
        resting_heart_rate_hz=payload.resting_heart_rate_hz,
        left_ear_sl_gain=payload.left_ear_sl_gain,
        right_ear_sl_gain=payload.right_ear_sl_gain,
        cluster_focus_hz=payload.cluster_focus_hz,
        calibrated_from_measurement=payload.calibrated_from_measurement,
    )
    try:
        artifact = KuramotoProtocolCompiler.compile(
            objective=payload.objective,
            dt_s=payload.dt_s,
            seed=payload.seed,
            structural_gain=payload.structural_gain,
            empirical_gain=payload.empirical_gain,
            noise_sigma=payload.noise_sigma,
            phase_frustration_rad=payload.phase_frustration_rad,
            axon_velocity_m_s=payload.axon_velocity_m_s,
            stimulus_drive=payload.stimulus_drive,
            stimulus_gain_rad_s=payload.stimulus_gain_rad_s,
            calibration=calibration,
            empirical_summary=empirical,
            target_indices=payload.target_indices,
            cluster_indices=payload.cluster_indices,
            plasticity_enabled=payload.plasticity_enabled,
            plasticity_eta=payload.plasticity_eta,
            plasticity_decay=payload.plasticity_decay,
            metastability_window=payload.metastability_window,
        )
        compiled_bridge = CompiledKuramotoBridge(artifact)
    except CompiledKuramotoRefusalError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        logger.warning("Compiled Kuramoto engine unavailable: %s", exc)
        raise HTTPException(status_code=503, detail=SCPN_ENGINE_UNAVAILABLE) from exc

    _bridge = compiled_bridge
    _bridge_source = compiled_bridge.backend_name
    prog = artifact.payload
    return {
        "status": "compiled",
        "has_rust": compiled_bridge.has_rust,
        "backend": compiled_bridge.backend_name,
        "model_name": prog["model_name"],
        "model_version": prog["model_version"],
        "program_sha256": artifact.program_sha256,
        "calibrated": artifact.calibrated,
        "illustrative": artifact.illustrative,
        "frequency_recipe": prog["frequency_recipe"],
        "objective": prog["objective"],
        "node_names": prog["node_names"],
        "edge_count": len(prog["edges"]),
        "snapshot": compiled_bridge.snapshot(),
        "audio_mapping": compiled_bridge.audio_mapping(),
    }


@router.post("/step")
async def scpn_step(n_steps: int = 1) -> Any:
    """Advance the active SCPN or compiled Kuramoto bridge by ``n_steps``."""
    b = _get_bridge()
    if _is_python_live_engine(b):
        try:
            state = b.evolve(n_steps=n_steps, method="rk4")
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {
            "snapshot": _python_snapshot(state, b.step_count),
            "audio_mapping": state["audio_params"],
        }
    if isinstance(b, CompiledKuramotoBridge):
        try:
            snap_dict = b.step(n_steps)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {
            "snapshot": snap_dict,
            "audio_mapping": b.audio_mapping(),
        }
    if isinstance(b, SCPNBridge | StochasticSCPNBridge):
        try:
            snap = b.step(n_steps)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        result: dict[str, Any] = {"snapshot": asdict(snap)}
        if isinstance(b, SCPNBridge):
            result["audio_mapping"] = b.audio_mapping()
        return result
    raise HTTPException(status_code=500, detail="Unexpected SCPN bridge backend")


@router.get("/state")
async def scpn_state() -> Any:
    """Return the current phase vector and order parameter(s) without stepping."""
    b = _get_bridge()
    if _is_python_live_engine(b):
        state = b.get_state()
        return {
            "theta": state["phases"],
            "r_global": state["R_global"],
            "step_count": b.step_count,
        }
    if isinstance(b, CompiledKuramotoBridge):
        return b.snapshot()
    if isinstance(b, SCPNBridge | StochasticSCPNBridge):
        return {
            "theta": b.theta,
            "r_global": b.r_global,
            "step_count": b.step_count,
        }
    raise HTTPException(status_code=500, detail="Unexpected SCPN bridge backend")


@router.get("/audio")
async def scpn_audio() -> Any:
    """Return entrainment audio parameters derived from the active bridge state."""
    b = _get_bridge()
    if _is_python_live_engine(b):
        return b.get_state()["audio_params"]
    if isinstance(b, SCPNBridge | CompiledKuramotoBridge):
        return b.audio_mapping()
    return {"error": "audio_mapping not available for stochastic bridge"}


@router.get("/sec")
async def scpn_sec(dt: float = 0.01) -> Any:
    """Evaluate the SEC Lyapunov functional on the active 16-layer state."""
    b = _get_bridge()
    if _is_python_live_engine(b):
        raise HTTPException(
            status_code=501,
            detail="SEC not available for Python SCPN live engine",
        )
    if isinstance(b, CompiledKuramotoBridge):
        try:
            sec = b.evaluate_sec(dt)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(
                status_code=501,
                detail="SEC not available for current compiled SCPN configuration",
            ) from exc
        return asdict(sec)
    if not isinstance(b, SCPNBridge):
        return {"error": "SEC not available for stochastic bridge"}
    try:
        sec = b.evaluate_sec(dt)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return asdict(sec)


@router.post("/reset")
async def scpn_reset() -> Any:
    """Reset the active SCPN or compiled Kuramoto bridge to `t = 0`."""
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
    """Search the SCPN parameter knowledge catalogue."""
    s = _get_store()
    return {"query": query, "result": s.retrieve(query)}


@router.post("/knowledge/sync")
async def sync_knowledge() -> Any:
    """Synchronise the in-memory knowledge store from the parameter catalogue."""
    s = _get_store()
    count = s.load_from_catalogue()
    return {"status": "synced", "parameters_loaded": count}


@router.get("/solfeggio-frequencies")
async def scpn_solfeggio_frequencies() -> Any:
    """Return the Solfeggio tone frequency catalogue."""
    return {
        "frequencies": list(_SOLFEGGIO_FREQUENCIES),
        "count": len(_SOLFEGGIO_FREQUENCIES),
    }


@router.get("/schumann-resonance")
async def scpn_schumann_resonance() -> Any:
    """Return Earth-ionosphere Schumann resonance harmonic frequencies."""
    return {
        "fundamental_hz": _SCHUMANN_FUNDAMENTAL_HZ,
        "harmonics": list(_SCHUMANN_HARMONICS),
        "count": len(_SCHUMANN_HARMONICS),
    }


@router.get("/layers/frequency-band")
async def scpn_layers_frequency_band(
    mode: Literal["upde", "compiled"] = "upde",
) -> Any:
    """Return the 16-node frequency-band table for either classic UPDE or compiled prior."""
    if mode == "compiled" and isinstance(_bridge, CompiledKuramotoBridge):
        prog = _bridge.artifact.payload
        layers_compiled: list[dict[str, Any]] = []
        for index, (name, omega) in enumerate(
            zip(prog["node_names"], prog["omega_rad_s"], strict=True), start=1
        ):
            hz = float(omega) / math.tau
            layers_compiled.append(
                {
                    "layer": index,
                    "name": str(name),
                    "omega_rad_s": round(float(omega), 3),
                    "frequency_hz": round(hz, 3),
                    "band": classify_brainwave_band(abs(hz)),
                }
            )
        return {"layers": layers_compiled, "count": len(layers_compiled)}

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
