# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Crossmodal
"""REST endpoints for cross-modal entrainment synchronization."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from fluctara.protocols.cross_modal import CrossModalSynchronizer

router = APIRouter(prefix="/api/v1/crossmodal", tags=["crossmodal"])

_engine: CrossModalSynchronizer | None = None


def _lazy() -> CrossModalSynchronizer:
    global _engine
    if _engine is None:
        from fluctara.protocols.cross_modal import CrossModalSynchronizer

        _engine = CrossModalSynchronizer()
    return _engine


class RegisterModalityRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    modality: str
    frequency: float = Field(10.0, gt=0)
    phase_offset: float = 0.0
    harmonic_ratio: float = 1.0


class SetMasterRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    frequency: float = Field(gt=0)
    mode: str = "phase_locked"


class UpdatePhaseRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    modality: str
    phase: float


class ApplyPatternRequest(BaseModel):
    pattern_name: str


@router.post("/register")
def register_modality(req: RegisterModalityRequest) -> Any:
    _lazy().register(
        req.modality,
        req.frequency,
        req.phase_offset,
        req.harmonic_ratio,
    )
    return {"status": "ok", "modality": req.modality}


@router.get("/master")
def get_master() -> Any:
    """Return current master clock state."""
    eng = _lazy()
    return {
        "master_frequency": eng._master_frequency if hasattr(eng, "_master_frequency") else 10.0,
        "sync_mode": eng._sync_mode.value if hasattr(eng, "_sync_mode") else "phase_lock",
        "master_phase": eng._master_phase if hasattr(eng, "_master_phase") else 0.0,
    }


@router.post("/master")
def set_master(req: SetMasterRequest) -> Any:
    from fluctara.protocols.cross_modal import SyncMode

    eng = _lazy()
    try:
        mode = SyncMode(req.mode)
    except ValueError:
        raise HTTPException(400, f"Invalid sync mode: {req.mode}") from None
    eng.set_master_frequency(req.frequency)
    eng.set_sync_mode(mode)
    return {"status": "ok", "frequency": req.frequency, "mode": req.mode}


@router.post("/update")
def update_phase(req: UpdatePhaseRequest) -> Any:
    _lazy().update_phase(req.modality, req.phase)
    return {"status": "ok"}


@router.post("/tick")
def tick() -> Any:
    return _lazy().tick()


@router.get("/state")
def get_state() -> Any:
    return _lazy().get_status()


@router.post("/pattern")
def apply_pattern(req: ApplyPatternRequest) -> Any:
    from fluctara.protocols.cross_modal import PATTERNS, SyncMode

    if req.pattern_name not in PATTERNS:
        raise HTTPException(404, f"Unknown pattern: {req.pattern_name}")
    pattern = PATTERNS[req.pattern_name]
    eng = _lazy()
    base = pattern["base_freq"]
    for m, cfg in pattern["modalities"].items():
        eng.register(m, base * cfg["ratio"], cfg["offset"], cfg["ratio"])
    eng.set_master_frequency(base)
    eng.set_sync_mode(SyncMode(pattern["sync_mode"]))
    return {"status": "applied", "pattern": req.pattern_name}


@router.get("/patterns")
def list_patterns() -> Any:
    from fluctara.protocols.cross_modal import PATTERNS

    return {"patterns": list(PATTERNS.keys())}


@router.get("/frequencies/schumann")
def schumann() -> Any:
    from fluctara.protocols.cross_modal import SCHUMANN_HARMONICS

    return {"harmonics": SCHUMANN_HARMONICS}


@router.get("/frequencies/solfeggio")
def solfeggio() -> Any:
    from fluctara.protocols.cross_modal import SOLFEGGIO

    return {"frequencies": SOLFEGGIO}


@router.get("/frequencies/golden")
def golden(base_hz: float = 8.0, count: int = 8) -> Any:
    from fluctara.protocols.cross_modal import golden_ratio_set

    return {"frequencies": golden_ratio_set(base_hz, count)}
