# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""REST routes for the SSGF geometry bridge."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter

from fluctara.scpn.ssgf import HAS_RUST, SSGFBridge

router = APIRouter(prefix="/api/v1/ssgf", tags=["ssgf"])

_bridge: SSGFBridge | None = None


def _get_bridge() -> SSGFBridge:
    global _bridge
    if _bridge is None:
        _bridge = SSGFBridge()
    return _bridge


@router.post("/init")
async def ssgf_init(
    n: int = 16,
    lr_z: float = 0.01,
    n_micro: int = 10,
    noise_amp: float = 0.02,
    pgbo_enabled: bool = True,
    seed: int = 42,
) -> Any:
    global _bridge
    _bridge = SSGFBridge(
        n=n,
        lr_z=lr_z,
        n_micro=n_micro,
        noise_amp=noise_amp,
        pgbo_enabled=pgbo_enabled,
        seed=seed,
    )
    return {"status": "initialized", "has_rust": HAS_RUST}


@router.post("/step")
async def ssgf_step(n_outer: int = 1) -> Any:
    b = _get_bridge()
    logs = b.step(n_outer)
    return {
        "logs": [asdict(log) for log in logs],
        "audio_mapping": b.audio_mapping(),
    }


@router.get("/state")
async def ssgf_state() -> Any:
    b = _get_bridge()
    return {
        "r_global": b.r_global,
        "step_count": b.step_count,
    }


@router.get("/audio")
async def ssgf_audio() -> Any:
    b = _get_bridge()
    return b.audio_mapping()


@router.post("/reset")
async def ssgf_reset() -> Any:
    global _bridge
    _bridge = None
    return {"status": "reset"}
