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

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from fluctara.first_use import made_once

if TYPE_CHECKING:
    from fluctara.protocols.cross_modal import CrossModalSynchronizer

router = APIRouter(prefix="/api/v1/crossmodal", tags=["crossmodal"])

_engine: CrossModalSynchronizer | None = None


@made_once
def _lazy() -> CrossModalSynchronizer:
    global _engine
    if _engine is None:
        from fluctara.protocols.cross_modal import CrossModalSynchronizer

        _engine = CrossModalSynchronizer()
    return _engine


class RegisterModalityRequest(BaseModel):
    """Payload for registering an entrainment modality with the synchroniser."""

    model_config = ConfigDict(allow_inf_nan=False)
    modality: str
    frequency: float = Field(10.0, gt=0)
    phase_offset: float = 0.0
    harmonic_ratio: float = 1.0


class SetMasterRequest(BaseModel):
    """Payload for setting the master clock frequency and synchronisation mode."""

    model_config = ConfigDict(allow_inf_nan=False)
    frequency: float = Field(gt=0)
    mode: str = "phase_locked"


class UpdatePhaseRequest(BaseModel):
    """Payload for feeding a measured modality phase (radians) into the synchroniser."""

    model_config = ConfigDict(allow_inf_nan=False)
    modality: str
    phase: float


class ApplyPatternRequest(BaseModel):
    """Payload naming a standard cross-modal entrainment pattern to load."""

    pattern_name: str


@router.post("/register")
def register_modality(req: RegisterModalityRequest) -> Any:
    """Register a modality with its target frequency, phase offset, and harmonic ratio."""
    _lazy().register(
        req.modality,
        req.frequency,
        req.phase_offset,
        req.harmonic_ratio,
    )
    return {"status": "ok", "modality": req.modality}


@router.get("/master")
def get_master() -> Any:
    """Return current master clock frequency, sync mode, and phase."""
    eng = _lazy()
    return {
        "master_frequency": eng.master_frequency,
        "sync_mode": eng.sync_mode.value,
        "master_phase": eng.master_phase,
    }


@router.post("/master")
def set_master(req: SetMasterRequest) -> Any:
    """Set the master clock frequency and synchronisation mode (400 on unknown mode)."""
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
    """Record a measured phase sample for a registered modality."""
    _lazy().update_phase(req.modality, req.phase)
    return {"status": "ok"}


@router.post("/tick")
def tick() -> Any:
    """Advance the master clock and return per-modality PLL corrections."""
    return _lazy().tick()


@router.get("/state")
def get_state() -> Any:
    """Return the master clock configuration and all registered modality states."""
    return _lazy().get_status()


@router.post("/pattern")
def apply_pattern(req: ApplyPatternRequest) -> Any:
    """Load a named cross-modal entrainment pattern onto the synchroniser."""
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
    """List the built-in cross-modal entrainment pattern names."""
    from fluctara.protocols.cross_modal import PATTERNS

    return {"patterns": list(PATTERNS.keys())}


@router.get("/frequencies/schumann")
def schumann() -> Any:
    """Return the published Schumann resonance harmonic frequencies (Hz)."""
    from fluctara.protocols.cross_modal import SCHUMANN_HARMONICS

    return {"harmonics": SCHUMANN_HARMONICS}


@router.get("/frequencies/solfeggio")
def solfeggio() -> Any:
    """Return the Solfeggio reference frequency mapping (Hz)."""
    from fluctara.protocols.cross_modal import SOLFEGGIO

    return {"frequencies": SOLFEGGIO}


@router.get("/frequencies/golden")
def golden(
    base_hz: float = Query(8.0, gt=0.0, le=20000.0, allow_inf_nan=False),
    count: int = Query(8, ge=1, le=32),
) -> Any:
    """Return ``count`` (1..32) golden-ratio harmonics scaled from finite positive ``base_hz``."""
    from fluctara.protocols.cross_modal import golden_ratio_set

    return {"frequencies": golden_ratio_set(base_hz, count)}
