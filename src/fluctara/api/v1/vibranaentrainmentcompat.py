# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — VIBRANA Entrainment Bridge Compatibility
"""Standalone-compatible /api/v2/vibrana-entrainment routes.

Backed by FLUCTARA's existing VIBRANAEngine. The bridge keeps thin
in-memory state for sync mode, harmonic divisor, and last visual params.
"""

from __future__ import annotations

from threading import RLock
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from fluctara.vibrana.engine import VIBRANAEngine

router = APIRouter(prefix="/api/v2/vibrana-entrainment", tags=["vibrana-entrainment"])

_MAX_VISUAL_FREQ = 15.0
_SYNC_MODES = ("direct", "harmonic", "sub_harmonic", "phase_locked", "biometric_adaptive")

_LOCK = RLock()
_state: dict[str, Any] = {
    "sync_mode": "harmonic",
    "phase_offset": 0.0,
    "biometric_override": False,
    "harmonic_divisor": 2,
    "last_visual_params": None,
}

_engine: VIBRANAEngine | None = None


def _get_engine() -> VIBRANAEngine:
    global _engine
    if _engine is None:
        _engine = VIBRANAEngine()
    return _engine


class AudioStateUpdate(BaseModel):
    audio_freq: float = Field(10.0, gt=0.0, le=200.0)
    coherence: float = Field(0.5, ge=0.0, le=1.0)
    amplitude: float = Field(0.5, ge=0.0, le=1.0)


class BiometricStateUpdate(BaseModel):
    hrv_rmssd: float | None = None
    heart_rate: float | None = None
    eeg_dominant_band: str | None = None


class SyncAudioBiometricRequest(BaseModel):
    audio: AudioStateUpdate
    biometrics: BiometricStateUpdate | None = None


class SyncConfigRequest(BaseModel):
    sync_mode: str = Field("harmonic")
    phase_offset: float = Field(0.0)
    biometric_override: bool = False
    harmonic_divisor: int = Field(2, ge=1, le=8)


class EntrainmentFeedback(BaseModel):
    visual_clarity: float = Field(0.5, ge=0.0, le=1.0)
    perceived_intensity: float = Field(0.5, ge=0.0, le=1.0)
    comfort: float = Field(0.5, ge=0.0, le=1.0)
    notes: str = ""


def _calculate_visual_params(
    audio: AudioStateUpdate, biometrics: BiometricStateUpdate | None
) -> dict[str, Any]:
    with _LOCK:
        sync_mode = _state["sync_mode"]
        divisor = max(1, int(_state["harmonic_divisor"]))
    if sync_mode == "direct":
        target_freq = audio.audio_freq
    elif sync_mode in ("harmonic", "sub_harmonic"):
        target_freq = audio.audio_freq / divisor
    elif sync_mode == "phase_locked":
        target_freq = audio.audio_freq
    else:  # biometric_adaptive
        target_freq = audio.audio_freq / divisor
        if biometrics and biometrics.hrv_rmssd is not None:
            modifier = max(0.5, min(1.5, biometrics.hrv_rmssd / 50.0))
            target_freq *= modifier
    target_freq = min(target_freq, _MAX_VISUAL_FREQ)
    params = {
        "visual_freq_hz": round(target_freq, 3),
        "intensity": round(audio.amplitude * audio.coherence, 3),
        "phase_offset": _state["phase_offset"],
        "sync_mode": sync_mode,
    }
    with _LOCK:
        _state["last_visual_params"] = params
    return params


@router.get("/status")
def vibrana_entrainment_status() -> dict[str, Any]:
    engine = _get_engine()
    with _LOCK:
        return {
            "service": "VIBRANA-Entrainment Bridge",
            "version": "1.0.0",
            "state": {
                "mode": engine.state.mode.value,
                "is_active": engine.state.is_active,
                "sync_mode": _state["sync_mode"],
                "harmonic_divisor": _state["harmonic_divisor"],
                "biometric_override": _state["biometric_override"],
            },
            "available_sync_modes": list(_SYNC_MODES),
        }


@router.post("/sync/audio")
def sync_from_audio(audio: AudioStateUpdate) -> dict[str, Any]:
    return _calculate_visual_params(audio, None)


@router.post("/sync/audio-biometric")
def sync_from_audio_biometric(request: SyncAudioBiometricRequest) -> dict[str, Any]:
    return _calculate_visual_params(request.audio, request.biometrics)


@router.post("/configure")
def configure_sync(config: SyncConfigRequest) -> dict[str, Any]:
    if config.sync_mode not in _SYNC_MODES:
        return {
            "error": f"Unknown sync_mode: {config.sync_mode}",
            "available": list(_SYNC_MODES),
        }
    with _LOCK:
        _state["sync_mode"] = config.sync_mode
        _state["phase_offset"] = config.phase_offset
        _state["biometric_override"] = config.biometric_override
        _state["harmonic_divisor"] = config.harmonic_divisor
    return {
        "sync_mode": config.sync_mode,
        "phase_offset": config.phase_offset,
        "biometric_override": config.biometric_override,
        "harmonic_divisor": config.harmonic_divisor,
    }


@router.post("/feedback")
def process_feedback(feedback: EntrainmentFeedback) -> dict[str, Any]:
    score = (feedback.visual_clarity + feedback.perceived_intensity + feedback.comfort) / 3.0
    return {
        "feedback_score": round(score, 3),
        "recommendation": (
            "Increase intensity"
            if score > 0.7
            else "Maintain current settings"
            if score > 0.4
            else "Reduce intensity"
        ),
    }


@router.get("/frequency-bands")
def get_frequency_bands() -> dict[str, Any]:
    return {
        "bands": [
            {"id": "delta", "range": "0.5-4 Hz", "effect": "Deep sleep, healing"},
            {"id": "theta", "range": "4-8 Hz", "effect": "Meditation, creativity"},
            {"id": "alpha", "range": "8-13 Hz", "effect": "Relaxation, calm focus"},
            {
                "id": "beta",
                "range": "13-30 Hz (subharmonic)",
                "effect": "Active focus, alertness",
            },
            {
                "id": "gamma",
                "range": "30+ Hz (subharmonic)",
                "effect": "Peak awareness, insight",
            },
        ],
        "safety_limit_hz": _MAX_VISUAL_FREQ,
        "photosensitivity_note": (
            "Visual frequencies above 15 Hz may trigger photosensitive reactions. "
            "The system automatically uses sub-harmonics for safety."
        ),
    }


@router.get("/recommended-settings")
def get_recommended_settings(
    goal: str = "relaxation", session_duration_minutes: int = 20
) -> dict[str, Any]:
    presets: dict[str, dict[str, Any]] = {
        "relaxation": {
            "sync_mode": "harmonic",
            "base_visual_freq": 4.0,
            "mode": "meditation",
            "harmonic_divisor": 2,
            "suggested_colors": "meditation",
        },
        "focus": {
            "sync_mode": "sub_harmonic",
            "base_visual_freq": 7.0,
            "mode": "focus",
            "harmonic_divisor": 2,
            "suggested_colors": "focus",
        },
        "sleep": {
            "sync_mode": "harmonic",
            "base_visual_freq": 2.0,
            "mode": "meditation",
            "harmonic_divisor": 4,
            "suggested_colors": "meditation",
        },
    }
    settings = presets.get(goal, presets["relaxation"])
    return {
        "goal": goal,
        "session_duration_minutes": session_duration_minutes,
        "settings": settings,
    }
