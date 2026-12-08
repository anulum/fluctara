# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — VIBRANA Entrainment Bridge Compatibility
"""Standalone-compatible /api/v2/vibrana-entrainment routes.

Backed by the caller's own SacredGeometryVisualizer
(:func:`fluctara.sacredgeometry.accounts.visualizer_for`), the one its ``/api/v1/vibrana``
routes and ``/ws/vibrana`` socket use. The bridge keeps thin in-memory state per account
for sync mode, harmonic divisor, and last visual params.

Heart rate, HRV and an EEG band are biometric, so ``/sync/audio-biometric`` with
``biometrics`` needs the explicit ``PUR-BIOMETRIC`` choice and otherwise answers 403
``privacy_choice_required``. In the ``biometric_adaptive`` mode the visual frequency is scaled
by HRV, so withdrawing the choice clears the caller's last visual parameters
(:func:`forget_entrainment_biometrics`).
"""

from __future__ import annotations

from threading import RLock
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.sacredgeometry.accounts import visualizer_for
from fluctara.visualization.photosensitivity import (
    MAXIMUM_GENERAL_FLASH_HZ,
    safe_subharmonic_hz,
)

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

router = APIRouter(prefix="/api/v2/vibrana-entrainment", tags=["vibrana-entrainment"])

_MAX_VISUAL_FREQ = MAXIMUM_GENERAL_FLASH_HZ
_SYNC_MODES = ("direct", "harmonic", "sub_harmonic", "phase_locked", "biometric_adaptive")

_LOCK = RLock()


def _new_state() -> dict[str, Any]:
    return {
        "sync_mode": "harmonic",
        "phase_offset": 0.0,
        "biometric_override": False,
        "harmonic_divisor": 2,
        "last_visual_params": None,
    }


# user_id -> per-user sync bridge state. The bridge sits behind the global
# AuthMiddleware, so each caller keeps its own sync mode, divisor, phase offset
# and last computed visual params; one account's /configure never reaches
# another's /status or /sync output.
_states: dict[str, dict[str, Any]] = {}


def forget_entrainment_biometrics(user_id: str, db: Session) -> int:
    """Clear ``user_id``'s last visual parameters, which HRV may have scaled; returns 1 or 0.

    The sync settings stay: they are the caller's choices, not readings. The state lives in
    process memory, so ``db`` is not needed, and no state is created just to forget it.
    """
    del db
    with _LOCK:
        state = _states.get(user_id)
        if state is None or state["last_visual_params"] is None:
            return 0
        state["last_visual_params"] = None
        return 1


def _state_for(user_id: str) -> dict[str, Any]:
    with _LOCK:
        return _states.setdefault(user_id, _new_state())


class AudioStateUpdate(BaseModel):
    """Audio carrier parameters used to compute synchronised visual settings."""

    model_config = ConfigDict(allow_inf_nan=False)
    audio_freq: float = Field(10.0, gt=0.0, le=200.0)
    coherence: float = Field(0.5, ge=0.0, le=1.0)
    amplitude: float = Field(0.5, ge=0.0, le=1.0)


class BiometricStateUpdate(BaseModel):
    """Optional caller-supplied biometric values for adaptive frequency scaling."""

    model_config = ConfigDict(allow_inf_nan=False)
    hrv_rmssd: float | None = None
    heart_rate: float | None = None
    eeg_dominant_band: str | None = None


class SyncAudioBiometricRequest(BaseModel):
    """Audio parameters with optional biometric readings for bridge synchronisation."""

    audio: AudioStateUpdate
    biometrics: BiometricStateUpdate | None = None


class SyncConfigRequest(BaseModel):
    """Per-account process-memory synchronisation configuration for the bridge."""

    model_config = ConfigDict(allow_inf_nan=False)
    sync_mode: str = Field("harmonic")
    phase_offset: float = Field(0.0)
    biometric_override: bool = False
    harmonic_divisor: int = Field(2, ge=1, le=8)


class EntrainmentFeedback(BaseModel):
    """Subjective session feedback scores used for intensity guidance."""

    model_config = ConfigDict(allow_inf_nan=False)
    visual_clarity: float = Field(0.5, ge=0.0, le=1.0)
    perceived_intensity: float = Field(0.5, ge=0.0, le=1.0)
    comfort: float = Field(0.5, ge=0.0, le=1.0)
    notes: str = ""


def _calculate_visual_params(
    audio: AudioStateUpdate, biometrics: BiometricStateUpdate | None, state: dict[str, Any]
) -> dict[str, Any]:
    with _LOCK:
        sync_mode = state["sync_mode"]
        divisor = max(1, int(state["harmonic_divisor"]))
        phase_offset = state["phase_offset"]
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
        target_freq, octave_divisor, clamped = safe_subharmonic_hz(target_freq, _MAX_VISUAL_FREQ)
        params = {
            "visual_freq_hz": round(target_freq, 3),
            "clamped": clamped,
            "octave_divisor": octave_divisor,
            "intensity": round(audio.amplitude * audio.coherence, 3),
            "phase_offset": phase_offset,
            "sync_mode": sync_mode,
        }
        state["last_visual_params"] = params
    return params


@router.get("/status")
def vibrana_entrainment_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return the caller's process-memory VIBRANA entrainment bridge status."""
    engine = visualizer_for(user_id)
    state = _state_for(user_id)
    with _LOCK:
        return {
            "service": "VIBRANA-Entrainment Bridge",
            "version": "1.0.0",
            "state": {
                "mode": engine.state.mode.value,
                "is_active": engine.state.is_active,
                "sync_mode": state["sync_mode"],
                "harmonic_divisor": state["harmonic_divisor"],
                "biometric_override": state["biometric_override"],
            },
            "available_sync_modes": list(_SYNC_MODES),
        }


@router.post("/sync/audio")
def sync_from_audio(
    audio: AudioStateUpdate, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Compute photosensitivity-safe visual parameters from audio inputs alone."""
    return _calculate_visual_params(audio, None, _state_for(user_id))


@router.post("/sync/audio-biometric")
def sync_from_audio_biometric(
    request: SyncAudioBiometricRequest, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Compute visual parameters from audio and readings; readings need the choice."""
    if request.biometrics is not None:
        require_biometric_choice(user_id)
    return _calculate_visual_params(request.audio, request.biometrics, _state_for(user_id))


@router.post("/configure")
def configure_sync(
    config: SyncConfigRequest, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Update the caller's process-memory VIBRANA bridge synchronisation settings."""
    if config.sync_mode not in _SYNC_MODES:
        return {
            "error": f"Unknown sync_mode: {config.sync_mode}",
            "available": list(_SYNC_MODES),
        }
    state = _state_for(user_id)
    with _LOCK:
        state["sync_mode"] = config.sync_mode
        state["phase_offset"] = config.phase_offset
        state["biometric_override"] = config.biometric_override
        state["harmonic_divisor"] = config.harmonic_divisor
    return {
        "sync_mode": config.sync_mode,
        "phase_offset": config.phase_offset,
        "biometric_override": config.biometric_override,
        "harmonic_divisor": config.harmonic_divisor,
    }


@router.post("/feedback")
def process_feedback(feedback: EntrainmentFeedback) -> dict[str, Any]:
    """Score subjective entrainment feedback and return an intensity recommendation."""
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
    """Return the reference brainwave bands and visual photosensitivity limit."""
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
            "Visual frequencies above 3 Hz (ITU-R BT.1702-3 Guideline 1) are folded by "
            "power-of-two octave sub-harmonics unless an instrument-calibrated harmonic "
            "display is bound."
        ),
    }


@router.get("/recommended-settings")
def get_recommended_settings(
    goal: str = "relaxation", session_duration_minutes: int = 20
) -> dict[str, Any]:
    """Return preset VIBRANA bridge settings for a named session goal."""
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


def erase_user_data(user_id: str) -> int:
    """Erase ``user_id``'s remaining process-memory VIBRANA entrainment settings.

    HRV-scaled visual parameters are cleared first by ``CMP-BIOMETRIC``
    (``forget_entrainment_biometrics``); this hook removes the remaining sync
    configuration state for ``user_id``.
    """
    with _LOCK:
        return int(_states.pop(user_id, None) is not None)
