# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multi-Protocol Entrainment Standalone Compatibility (Batch C)
"""Standalone-compatible /api/v2/phase14/* routes (Batch C expansion).

Adds the 17 multi-protocol entrainment, session lifecycle, cross-modal
sync, biofeedback, intensity, and status routes exposed by
`add_phase14_endpoints.py` in the CCW standalone application. The
sibling `fluctara.api.v1.adaptiveprotocolcompat` router provides the
adaptive protocol family; this router completes the surface with the
multi-protocol entrainment and cross-modal sync capabilities. The
`/api/v2/phase14` URL prefix is retained as the client's published API
epoch; the module name describes the routed capability.

``POST /biofeedback`` receives a body reading, so it needs the caller's
``PUR-BIOMETRIC`` choice, and withdrawing that choice forgets the session's
readings (:func:`forget_session_biofeedback`). A session keeps at most
:data:`MAX_BIOFEEDBACK_SOURCES` named sources, each an identifier of at most
32 characters (since 2026-11-24; before, any number of free-text sources were
kept without the choice).
"""

from __future__ import annotations

import math
from threading import RLock
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from fluctara.api.retention import checked
from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.protocols.schumann import SCHUMANN_HARMONICS_HZ

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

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

_SCHUMANN_HARMONICS: tuple[float, ...] = SCHUMANN_HARMONICS_HZ
_SOLFEGGIO: tuple[float, ...] = (174.0, 285.0, 396.0, 417.0, 528.0, 639.0, 741.0, 852.0, 963.0)
_GOLDEN_RATIO = (1.0 + 5.0**0.5) / 2.0


_LOCK = RLock()

MAX_BIOFEEDBACK_SOURCES = 16
"""The most distinct biofeedback sources one session keeps; a new one beyond it is refused."""


def _new_session_state() -> dict[str, Any]:
    return {
        "active": False,
        "paused": False,
        "protocol": None,
        "started_at": None,
        "current_phase": None,
        "entrainment_score": 0.0,
        "coherence_score": 0.0,
        "biofeedback": {},
    }


def _new_sync_state() -> dict[str, Any]:
    return {
        "mode": "free_running",
        "master_frequency_hz": 10.0,
        "running": False,
        "registered_modalities": list(_MODALITIES),
    }


# Owner-namespaced entrainment session + cross-modal sync state: user_id ->
# state. Each authenticated caller drives and observes only their own session
# (active protocol, current phase, biofeedback readings and the derived
# entrainment/coherence scores) and their own sync configuration. These lived
# in a single process-global dict, so behind the global AuthMiddleware any
# caller's /session/start silently clobbered every other caller's active
# session, biofeedback readings from different accounts co-mingled into one
# dict (corrupting the shared derived scores), and /session/status leaked
# another account's active protocol and biofeedback-derived score.
_sessions: dict[str, dict[str, Any]] = {}
_syncs: dict[str, dict[str, Any]] = {}


def _session_for(user_id: str) -> dict[str, Any]:
    return _sessions.setdefault(user_id, _new_session_state())


def _sync_for(user_id: str) -> dict[str, Any]:
    return _syncs.setdefault(user_id, _new_sync_state())


def forget_session_biofeedback(user_id: str, db: Session) -> int:
    """Forget ``user_id``'s biofeedback readings and the scores derived from them.

    Returns how many readings were dropped. The session itself (protocol, phase, pause)
    stays: it holds the caller's choices, not readings. The state lives in process memory,
    so ``db`` is not needed, and no session is created just to forget it.
    """
    del db
    with _LOCK:
        session = _sessions.get(user_id)
        if session is None or not session["biofeedback"]:
            return 0
        dropped = len(session["biofeedback"])
        session["biofeedback"] = {}
        session["entrainment_score"] = 0.0
        session["coherence_score"] = 0.0
        return dropped


def _reject_bool(value: Any) -> Any:
    if isinstance(value, bool):
        raise ValueError("Boolean values are not valid numeric inputs")
    return value


_NonBoolFloat = Annotated[float, BeforeValidator(_reject_bool)]


class StartSessionRequest(BaseModel):
    """Request body for starting a template entrainment session."""

    protocol: str


class CustomProtocolRequest(BaseModel):
    """Request body for starting a custom multi-phase entrainment session."""

    name: str
    phases: list[dict[str, Any]] = Field(default_factory=list)
    adaptation_strategy: str = "fixed"


class BiofeedbackUpdate(BaseModel):
    """Request body for submitting a caller biofeedback reading."""

    model_config = ConfigDict(allow_inf_nan=False)
    source: str = Field(..., pattern=r"^[a-z][a-z0-9_]{0,31}$")
    value: _NonBoolFloat


class SyncModeRequest(BaseModel):
    """Request body for changing the cross-modal synchronisation mode."""

    mode: str


class FrequencyRequest(BaseModel):
    """Request body for updating the cross-modal master frequency in hertz."""

    model_config = ConfigDict(allow_inf_nan=False)
    frequency: _NonBoolFloat = Field(..., gt=0.0, le=200.0)


class IntensityRequest(BaseModel):
    """Request body for updating global entrainment intensity."""

    model_config = ConfigDict(allow_inf_nan=False)
    intensity: _NonBoolFloat = Field(..., ge=0.0, le=1.0)


# -----------------------------------------------------------------------------
# Routes — Multi-protocol entrainment
# -----------------------------------------------------------------------------


@router.get("/protocols")
def get_protocol_templates() -> dict[str, Any]:
    """Return all built-in multi-protocol entrainment templates."""
    return {
        "protocols": {k: {**v, "phases": list(v["phases"])} for k, v in _PROTOCOL_TEMPLATES.items()}
    }


@router.post("/session/start")
def start_entrainment_session(
    request: StartSessionRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Start a template entrainment session for the authenticated caller."""
    if request.protocol not in _PROTOCOL_TEMPLATES:
        raise HTTPException(404, "Protocol not found")
    template = _PROTOCOL_TEMPLATES[request.protocol]
    with _LOCK:
        session = _session_for(user_id)
        session["active"] = True
        session["paused"] = False
        session["protocol"] = request.protocol
        session["started_at"] = 0.0
        session["current_phase"] = template["phases"][0]
    return {
        "started": True,
        "protocol": request.protocol,
        "name": template["name"],
        "duration_sec": template["duration_sec"],
        "phases": list(template["phases"]),
    }


@router.post("/session/start-custom")
def start_custom_session(
    request: CustomProtocolRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Start a custom-phase entrainment session for the authenticated caller."""
    if not request.phases:
        raise HTTPException(400, "Custom protocol must have at least one phase")
    with _LOCK:
        session = _sessions.get(user_id) or _new_session_state()
        _sessions[user_id] = checked(
            {
                **session,
                "active": True,
                "paused": False,
                "protocol": "custom",
                "started_at": 0.0,
                "current_phase": request.phases[0].get("name", "phase_0"),
            }
        )
    return {
        "started": True,
        "protocol": "custom",
        "name": request.name,
        "phases_loaded": len(request.phases),
        "adaptation_strategy": request.adaptation_strategy,
    }


@router.post("/session/stop")
def stop_entrainment_session(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Stop the authenticated caller's active entrainment session."""
    with _LOCK:
        session = _session_for(user_id)
        session["active"] = False
        session["paused"] = False
        session["current_phase"] = None
    return {"stopped": True}


@router.post("/session/pause")
def pause_entrainment_session(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Pause the authenticated caller's active entrainment session."""
    with _LOCK:
        session = _session_for(user_id)
        if not session["active"]:
            return {"success": False, "reason": "no active session"}
        session["paused"] = True
    return {"success": True}


@router.post("/session/resume")
def resume_entrainment_session(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Resume the authenticated caller's paused entrainment session."""
    with _LOCK:
        session = _session_for(user_id)
        if not session["active"] or not session["paused"]:
            return {"success": False, "reason": "session not paused"}
        session["paused"] = False
    return {"success": True}


@router.get("/session/status")
def get_session_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return the authenticated caller's current entrainment session status."""
    with _LOCK:
        session = _session_for(user_id)
        return {
            "active": session["active"],
            "paused": session["paused"],
            "protocol": session["protocol"],
            "current_phase": session["current_phase"],
            "entrainment_score": session["entrainment_score"],
            "coherence_score": session["coherence_score"],
        }


@router.get("/session/modalities")
def get_modality_status() -> dict[str, Any]:
    """Return the default status of all registered entrainment modalities."""
    return {
        "modalities": [
            {"name": modality, "enabled": True, "intensity": 0.5} for modality in _MODALITIES
        ]
    }


@router.post("/biofeedback")
def update_biofeedback(
    request: BiofeedbackUpdate,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Record a caller biofeedback reading and recompute bounded scores.

    Needs ``PUR-BIOMETRIC``. A source beyond :data:`MAX_BIOFEEDBACK_SOURCES` distinct ones
    is refused with 422; a known source is updated in place.
    """
    require_biometric_choice(user_id)
    with _LOCK:
        session = _session_for(user_id)
        readings = session["biofeedback"]
        if request.source not in readings and len(readings) >= MAX_BIOFEEDBACK_SOURCES:
            raise HTTPException(
                422, f"A session keeps at most {MAX_BIOFEEDBACK_SOURCES} biofeedback sources"
            )
        updated = {**readings, request.source: request.value}
        # Derive a deterministic bounded entrainment score in [0.0, 1.0] without
        # overflowing float64 when summing large finite readings.
        values = list(updated.values())
        count = len(values)
        scaled_mean = math.fsum((v / count) / 10.0 for v in values)
        entrainment = round(max(0.0, min(1.0, scaled_mean)), 3)
        _sessions[user_id] = checked(
            {
                **session,
                "biofeedback": updated,
                "entrainment_score": entrainment,
                "coherence_score": round(max(0.0, 1.0 - abs(entrainment - 0.7)), 3),
            }
        )
    return {"success": True}


# -----------------------------------------------------------------------------
# Routes — Cross-modal sync
# -----------------------------------------------------------------------------


@router.get("/sync/status")
def get_sync_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return the authenticated caller's cross-modal sync configuration."""
    with _LOCK:
        sync = _sync_for(user_id)
        return {
            "mode": sync["mode"],
            "master_frequency_hz": sync["master_frequency_hz"],
            "running": sync["running"],
            "registered_modalities": list(sync["registered_modalities"]),
        }


@router.post("/sync/mode")
def set_sync_mode(
    request: SyncModeRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Update the authenticated caller's cross-modal synchronisation mode."""
    if request.mode not in _SYNC_MODES:
        raise HTTPException(400, "Invalid sync mode")
    with _LOCK:
        _sync_for(user_id)["mode"] = request.mode
    return {"success": True, "mode": request.mode}


@router.post("/sync/frequency")
def set_master_frequency(
    request: FrequencyRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Update the authenticated caller's cross-modal master frequency."""
    with _LOCK:
        _sync_for(user_id)["master_frequency_hz"] = request.frequency
    return {"success": True, "frequency": request.frequency}


@router.get("/sync/alignment")
def get_phase_alignment() -> dict[str, Any]:
    """Return the deterministic cross-modal phase alignment matrix."""
    # Synthesised deterministic alignment matrix (cosine similarity by index)
    alignment: dict[str, dict[str, float]] = {}
    for i, mod_a in enumerate(_MODALITIES):
        alignment[mod_a] = {}
        for j, mod_b in enumerate(_MODALITIES):
            alignment[mod_a][mod_b] = round(math.cos((i - j) * 0.3), 3)
    return {"alignment": alignment}


@router.get("/sync/patterns")
def get_entrainment_patterns() -> dict[str, Any]:
    """Return built-in cross-modal entrainment binding patterns."""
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
def get_harmonic_frequencies(
    base_freq: float = Query(10.0, gt=0.0, le=20_000.0, allow_inf_nan=False),
) -> dict[str, Any]:
    """Compute harmonic, subharmonic, golden-ratio, Schumann, and Solfeggio sets."""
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
    """Validate and echo the requested global entrainment intensity."""
    return {"success": True, "intensity": request.intensity}


@router.get("/status")
def get_phase14_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return the aggregate subsystem status for the authenticated caller."""
    with _LOCK:
        session = _session_for(user_id)
        sync = _sync_for(user_id)
        session_active = session["active"]
        coordinator_state = (
            "paused" if session["paused"] else "running" if session_active else "idle"
        )
        sync_running = sync["running"]
        registered_count = len(sync["registered_modalities"])
    return {
        "phase": 14,
        "name": "Multi-Protocol Entrainment System",
        "available": True,
        "components": {
            "entrainment_coordinator": {
                "state": coordinator_state,
                "session_active": session_active,
            },
            "sync_engine": {
                "running": sync_running,
                "registered_modalities": registered_count,
            },
            "adaptive_engine": {
                "profiles_loaded": 0,
                "optimizers_active": 0,
            },
        },
    }


def erase_user_data(user_id: str) -> int:
    """Erase ``user_id``'s entrainment session settings and cross-modal sync state.

    Biofeedback readings are cleared first by ``CMP-BIOMETRIC``
    (``forget_session_biofeedback``); this hook removes the remaining session
    and sync configuration records.
    """
    removed = 0
    with _LOCK:
        if _sessions.pop(user_id, None) is not None:
            removed += 1
        if _syncs.pop(user_id, None) is not None:
            removed += 1
    return removed
