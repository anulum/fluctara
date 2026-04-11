# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Phase 14 Multi-Protocol Standalone Compatibility (Batch C)
"""Standalone-compatible /api/v2/phase14/* routes (Batch C expansion).

Adds the 17 multi-protocol entrainment, session lifecycle, cross-modal
sync, biofeedback, intensity, and status routes exposed by
`add_phase14_endpoints.py` in the CCW standalone application. The
existing `fluctara.api.v1.phase14` router already provides the adaptive
protocol family; this sibling compat router completes the surface.
"""

from __future__ import annotations

import math
from threading import RLock
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v2/phase14", tags=["phase14-compat"])


_PROTOCOL_TEMPLATES: dict[str, dict[str, Any]] = {
    "deep_relaxation": {
        "name": "Deep Relaxation",
        "target_state": "alpha",
        "duration_sec": 1500,
        "phases": ["settle", "alpha_hold", "integration"],
    },
    "focus_peak": {
        "name": "Focus Peak",
        "target_state": "beta",
        "duration_sec": 1800,
        "phases": ["ramp", "peak", "cooldown"],
    },
    "meditation_journey": {
        "name": "Meditation Journey",
        "target_state": "theta",
        "duration_sec": 2400,
        "phases": ["settle", "theta_drift", "return"],
    },
    "sleep_onset": {
        "name": "Sleep Onset",
        "target_state": "delta",
        "duration_sec": 3600,
        "phases": ["wind_down", "theta_drift", "delta_hold"],
    },
    "gamma_cognition": {
        "name": "Gamma Cognition",
        "target_state": "gamma",
        "duration_sec": 1200,
        "phases": ["warm_up", "gamma_burst", "integration"],
    },
}

_MODALITIES: tuple[str, ...] = (
    "audio_binaural",
    "audio_isochronic",
    "visual_flicker",
    "haptic_vibration",
    "bone_conduction",
)

_SYNC_MODES: tuple[str, ...] = (
    "free_running",
    "master_slave",
    "phase_locked",
    "harmonic",
)

_SCHUMANN_HARMONICS: tuple[float, ...] = (7.83, 14.3, 20.8, 27.3, 33.8)
_SOLFEGGIO: tuple[float, ...] = (174.0, 285.0, 396.0, 417.0, 528.0, 639.0, 741.0, 852.0, 963.0)
_GOLDEN_RATIO = (1.0 + 5.0**0.5) / 2.0


_LOCK = RLock()
_session_state: dict[str, Any] = {
    "active": False,
    "paused": False,
    "protocol": None,
    "started_at": None,
    "current_phase": None,
    "entrainment_score": 0.0,
    "coherence_score": 0.0,
    "biofeedback": {},
}
_sync_state: dict[str, Any] = {
    "mode": "free_running",
    "master_frequency_hz": 10.0,
    "running": False,
    "registered_modalities": list(_MODALITIES),
}


class StartSessionRequest(BaseModel):
    protocol: str


class CustomProtocolRequest(BaseModel):
    name: str
    phases: list[dict[str, Any]] = Field(default_factory=list)
    adaptation_strategy: str = "fixed"


class BiofeedbackUpdate(BaseModel):
    source: str
    value: float


class SyncModeRequest(BaseModel):
    mode: str


class FrequencyRequest(BaseModel):
    frequency: float = Field(..., gt=0.0, le=200.0)


class IntensityRequest(BaseModel):
    intensity: float = Field(..., ge=0.0, le=1.0)


# -----------------------------------------------------------------------------
# Routes — Multi-protocol entrainment
# -----------------------------------------------------------------------------


@router.get("/protocols")
def get_protocol_templates() -> dict[str, Any]:
    return {"protocols": {k: dict(v) for k, v in _PROTOCOL_TEMPLATES.items()}}


@router.post("/session/start")
def start_entrainment_session(request: StartSessionRequest) -> dict[str, Any]:
    if request.protocol not in _PROTOCOL_TEMPLATES:
        raise HTTPException(404, f"Protocol '{request.protocol}' not found")
    template = _PROTOCOL_TEMPLATES[request.protocol]
    with _LOCK:
        _session_state["active"] = True
        _session_state["paused"] = False
        _session_state["protocol"] = request.protocol
        _session_state["started_at"] = 0.0
        _session_state["current_phase"] = template["phases"][0]
    return {
        "started": True,
        "protocol": request.protocol,
        "name": template["name"],
        "duration_sec": template["duration_sec"],
        "phases": template["phases"],
    }


@router.post("/session/start-custom")
def start_custom_session(request: CustomProtocolRequest) -> dict[str, Any]:
    if not request.phases:
        raise HTTPException(400, "Custom protocol must have at least one phase")
    with _LOCK:
        _session_state["active"] = True
        _session_state["paused"] = False
        _session_state["protocol"] = "custom"
        _session_state["current_phase"] = request.phases[0].get("name", "phase_0")
    return {
        "started": True,
        "protocol": "custom",
        "name": request.name,
        "phases_loaded": len(request.phases),
        "adaptation_strategy": request.adaptation_strategy,
    }


@router.post("/session/stop")
def stop_entrainment_session() -> dict[str, Any]:
    with _LOCK:
        _session_state["active"] = False
        _session_state["paused"] = False
        _session_state["current_phase"] = None
    return {"stopped": True}


@router.post("/session/pause")
def pause_entrainment_session() -> dict[str, Any]:
    with _LOCK:
        if not _session_state["active"]:
            return {"success": False, "reason": "no active session"}
        _session_state["paused"] = True
    return {"success": True}


@router.post("/session/resume")
def resume_entrainment_session() -> dict[str, Any]:
    with _LOCK:
        if not _session_state["active"] or not _session_state["paused"]:
            return {"success": False, "reason": "session not paused"}
        _session_state["paused"] = False
    return {"success": True}


@router.get("/session/status")
def get_session_status() -> dict[str, Any]:
    with _LOCK:
        return {
            "active": _session_state["active"],
            "paused": _session_state["paused"],
            "protocol": _session_state["protocol"],
            "current_phase": _session_state["current_phase"],
            "entrainment_score": _session_state["entrainment_score"],
            "coherence_score": _session_state["coherence_score"],
        }


@router.get("/session/modalities")
def get_modality_status() -> dict[str, Any]:
    return {
        "modalities": [
            {"name": modality, "enabled": True, "intensity": 0.5} for modality in _MODALITIES
        ]
    }


@router.post("/biofeedback")
def update_biofeedback(request: BiofeedbackUpdate) -> dict[str, Any]:
    with _LOCK:
        _session_state["biofeedback"][request.source] = request.value
        # Derive a deterministic entrainment score from biofeedback values.
        # At this point we've just inserted a value, so the list is non-empty.
        values = list(_session_state["biofeedback"].values())
        _session_state["entrainment_score"] = round(min(1.0, sum(values) / len(values) / 10.0), 3)
        _session_state["coherence_score"] = round(
            max(0.0, 1.0 - abs(_session_state["entrainment_score"] - 0.7)), 3
        )
    return {"success": True}


# -----------------------------------------------------------------------------
# Routes — Cross-modal sync
# -----------------------------------------------------------------------------


@router.get("/sync/status")
def get_sync_status() -> dict[str, Any]:
    with _LOCK:
        return {
            "mode": _sync_state["mode"],
            "master_frequency_hz": _sync_state["master_frequency_hz"],
            "running": _sync_state["running"],
            "registered_modalities": list(_sync_state["registered_modalities"]),
        }


@router.post("/sync/mode")
def set_sync_mode(request: SyncModeRequest) -> dict[str, Any]:
    if request.mode not in _SYNC_MODES:
        raise HTTPException(400, f"Invalid sync mode: {request.mode}")
    with _LOCK:
        _sync_state["mode"] = request.mode
    return {"success": True, "mode": request.mode}


@router.post("/sync/frequency")
def set_master_frequency(request: FrequencyRequest) -> dict[str, Any]:
    with _LOCK:
        _sync_state["master_frequency_hz"] = request.frequency
    return {"success": True, "frequency": request.frequency}


@router.get("/sync/alignment")
def get_phase_alignment() -> dict[str, Any]:
    # Synthesised deterministic alignment matrix (cosine similarity by index)
    alignment: dict[str, dict[str, float]] = {}
    for i, mod_a in enumerate(_MODALITIES):
        alignment[mod_a] = {}
        for j, mod_b in enumerate(_MODALITIES):
            alignment[mod_a][mod_b] = round(math.cos((i - j) * 0.3), 3)
    return {"alignment": alignment}


@router.get("/sync/patterns")
def get_entrainment_patterns() -> dict[str, Any]:
    return {
        "patterns": [
            {"name": "cross_modal_coherence", "modalities": list(_MODALITIES)},
            {
                "name": "audio_visual_binding",
                "modalities": ["audio_binaural", "visual_flicker"],
            },
            {
                "name": "haptic_audio_sync",
                "modalities": ["audio_isochronic", "haptic_vibration"],
            },
            {
                "name": "bone_conduction_binding",
                "modalities": ["bone_conduction", "audio_binaural"],
            },
        ]
    }


@router.get("/sync/harmonics")
def get_harmonic_frequencies(base_freq: float = 10.0) -> dict[str, Any]:
    harmonics = [round(base_freq * i, 3) for i in range(1, 8)]
    subharmonics = [round(base_freq / i, 3) for i in range(1, 5)]
    golden = [round(base_freq * (_GOLDEN_RATIO**i), 3) for i in range(-2, 3)]
    return {
        "base_frequency": base_freq,
        "harmonics": harmonics,
        "subharmonics": subharmonics,
        "golden_ratio": golden,
        "schumann": list(_SCHUMANN_HARMONICS),
        "solfeggio": list(_SOLFEGGIO),
    }


# -----------------------------------------------------------------------------
# Routes — Intensity and status
# -----------------------------------------------------------------------------


@router.post("/intensity")
def set_global_intensity(request: IntensityRequest) -> dict[str, Any]:
    return {"success": True, "intensity": request.intensity}


@router.get("/status")
def get_phase14_status() -> dict[str, Any]:
    with _LOCK:
        coordinator_state = (
            "paused"
            if _session_state["paused"]
            else "running"
            if _session_state["active"]
            else "idle"
        )
        registered_count = len(_sync_state["registered_modalities"])
    return {
        "phase": 14,
        "name": "Multi-Protocol Entrainment System",
        "available": True,
        "components": {
            "entrainment_coordinator": {
                "state": coordinator_state,
                "session_active": _session_state["active"],
            },
            "sync_engine": {
                "running": _sync_state["running"],
                "registered_modalities": registered_count,
            },
            "adaptive_engine": {
                "profiles_loaded": 0,
                "optimizers_active": 0,
            },
        },
    }
