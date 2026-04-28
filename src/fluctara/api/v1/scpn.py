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

import math
from dataclasses import asdict
from typing import Any

from fastapi import APIRouter

from fluctara.scpn.bridge import _HAS_RUST, SCPNBridge, StochasticSCPNBridge
from fluctara.scpn.knowledge import KnowledgeStore

router = APIRouter(prefix="/api/v1/scpn", tags=["scpn"])

_bridge: SCPNBridge | StochasticSCPNBridge | None = None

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

_SCHUMANN_HARMONICS: tuple[float, ...] = (7.83, 14.3, 20.8, 27.3, 33.8)
_SCHUMANN_FUNDAMENTAL_HZ = 7.83


def _band_for_frequency(hz: float) -> str:
    if hz < 4.0:
        return "delta"
    if hz < 8.0:
        return "theta"
    if hz < 13.0:
        return "alpha"
    if hz < 30.0:
        return "beta"
    return "gamma"


def _get_bridge() -> SCPNBridge | StochasticSCPNBridge:
    global _bridge
    if _bridge is None:
        _bridge = SCPNBridge()
    return _bridge


@router.post("/init")
async def scpn_init(
    dt: float = 0.01,
    field_pressure: float = 0.1,
    noise_amplitude: float = 0.05,
) -> Any:
    global _bridge
    _bridge = SCPNBridge(
        dt=dt,
        field_pressure=field_pressure,
        noise_amplitude=noise_amplitude,
    )
    return {"status": "initialized", "has_rust": _HAS_RUST}


@router.post("/step")
async def scpn_step(n_steps: int = 1) -> Any:
    b = _get_bridge()
    snap = b.step(n_steps)
    result: dict[str, Any] = {"snapshot": asdict(snap)}
    if isinstance(b, SCPNBridge):
        result["audio_mapping"] = b.audio_mapping()
    return result


@router.get("/state")
async def scpn_state() -> Any:
    b = _get_bridge()
    return {
        "theta": b.theta,
        "r_global": b.r_global,
        "step_count": b.step_count,
    }


@router.get("/audio")
async def scpn_audio() -> Any:
    b = _get_bridge()
    if not isinstance(b, SCPNBridge):
        return {"error": "audio_mapping not available for stochastic bridge"}
    return b.audio_mapping()


@router.get("/sec")
async def scpn_sec(dt: float = 0.01) -> Any:
    b = _get_bridge()
    if not isinstance(b, SCPNBridge):
        return {"error": "SEC not available for stochastic bridge"}
    sec = b.evaluate_sec(dt)
    return asdict(sec)


@router.post("/reset")
async def scpn_reset() -> Any:
    global _bridge
    if _bridge is not None and hasattr(_bridge, "reset"):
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
                "band": _band_for_frequency(hz),
            }
        )
    return {"layers": layers, "count": len(layers)}
