# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — AI Content Generation Standalone Compatibility (Batch C)
"""Compatibility routes for guided-session scripts under ``/api/v5/ai-content``.

A script is assembled from a written template library: an opening, a breathing pattern,
a visualisation theme and a closing, chosen by the intent and the requested duration. No
model writes anything, and the routes say so (:data:`SCRIPT_METHOD`).

The breathing pattern is one of the cited catalogue of
:mod:`fluctara.protocols.breath_patterns`, paired with the intent the way the
compatibility breath pacer recommends (sleep → 4-7-8, stress relief → cyclic sighing,
focus → box breathing, relaxation → coherence). An intent without a cited pattern, such
as ``energy``, gets no breathing segment and no breathing guide.

The biometric labels (``stressed``, ``anxious``, ``flow`` and the rest) are threshold
rules over the values the client sends, stated with :data:`STATE_BASIS` wherever a label
is published; they are product design thresholds, not clinical criteria, and the wording
now reports what was sent rather than announcing what the person feels.

Content and sessions are per-account process state, bounded by :data:`MAX_CONTENT` and
:data:`MAX_SESSIONS`, and lost on restart.

Generated content and active sessions are stamped with the caller's
account id at creation. Every route that resolves a content or session by
its id (get / session-start / adapt / complete) goes through
``_owned_content`` / ``_owned_session``, which return 404 unless the
caller owns the record, so one account can neither read another's
generated script (built from their biometric context) nor adapt or
complete another's session. A foreign id is indistinguishable from a
missing one (no existence oracle).

Heart rate, HRV, coherence, EEG band powers and stress are biometric, and a state
label computed from them is derived from them. A script generated from a biometric
context, a real-time adaptation and a dynamic mix need the explicit
``PUR-BIOMETRIC`` choice and otherwise answer 403 ``privacy_choice_required``; a
script without a biometric context does not. Withdrawing the choice drops the
caller's scripts that carry such a label and the sessions running them
(:func:`forget_script_biometrics`).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from threading import RLock
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.protocols.breath_patterns import PATTERNS as CITED_PATTERNS
from fluctara.protocols.breath_patterns import CitedBreathPattern, PhaseKind

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

router = APIRouter(prefix="/api/v5/ai-content", tags=["ai-content"])

MAX_CONTENT = 500
"""Most generated scripts one account may hold."""

MAX_SESSIONS = 20
"""Most sessions one account may hold open."""

SCRIPT_METHOD = "template_library"
"""How a script is produced: written segments assembled by intent and duration."""

STATE_BASIS = (
    "Threshold rule over the values the client sent: stress index above 70 stressed, "
    "coherence above 0.8 flow, HRV below 30 anxious, alpha power above 60 relaxed, theta "
    "power above 60 drowsy, gamma power above 50 focused, relaxation index above 60 calm, "
    "otherwise alert, and unknown without values. Product design thresholds, not clinical "
    "criteria, and the values are reported by the client, not measured here."
)
"""What a state label is derived from."""


class SessionIntent(StrEnum):
    """Session intents supported by the template-based guided-script library."""

    RELAXATION = "relaxation"
    FOCUS = "focus"
    SLEEP = "sleep"
    MEDITATION = "meditation"
    CREATIVITY = "creativity"
    ENERGY = "energy"
    STRESS_RELIEF = "stress_relief"
    DEEP_WORK = "deep_work"
    RECOVERY = "recovery"
    EXPLORATION = "exploration"


class ContentType(StrEnum):
    """Script presentation types accepted by the guided-content compatibility routes."""

    GUIDED_MEDITATION = "guided_meditation"
    BREATHING_GUIDE = "breathing_guide"
    VISUALIZATION = "visualization"
    AFFIRMATION = "affirmation"
    BODY_SCAN = "body_scan"
    AMBIENT_NARRATIVE = "ambient_narrative"
    SOUNDSCAPE_DESCRIPTION = "soundscape_description"
    PROTOCOL_INSTRUCTIONS = "protocol_instructions"


class BiometricState(StrEnum):
    """Client-reported threshold labels used by the guided-script template rules."""

    STRESSED = "stressed"
    ANXIOUS = "anxious"
    CALM = "calm"
    RELAXED = "relaxed"
    FOCUSED = "focused"
    DROWSY = "drowsy"
    ALERT = "alert"
    FLOW = "flow"
    UNKNOWN = "unknown"


_MEDITATION_OPENINGS: tuple[str, ...] = (
    "Find a comfortable position and allow your eyes to gently close.",
    "Take a moment to settle into your space, feeling the support beneath you.",
    "Begin by noticing the natural rhythm of your breath.",
    "Let your attention draw inward, leaving the outside world behind.",
    "As you settle into stillness, notice the sensations in your body.",
)

#: How each phase of a cited pattern is spoken in a script.
_PHASE_WORDS: dict[PhaseKind, str] = {
    PhaseKind.INHALE: "breathe in",
    PhaseKind.INHALE_TOP_UP: "breathe in again",
    PhaseKind.HOLD_IN: "hold",
    PhaseKind.EXHALE: "breathe out",
    PhaseKind.HOLD_OUT: "pause",
}


def _script_pattern(pattern: CitedBreathPattern) -> dict[str, Any]:
    """Project a catalogue pattern into the shape a script and its guide carry."""
    return {
        "pattern_id": pattern.pattern_id,
        "name": pattern.name,
        "phases": [[phase.kind.value, phase.seconds] for phase in pattern.phases],
        "citation": pattern.citation,
        "timing_source": pattern.timing_source.value,
    }


def _spoken(pattern: CitedBreathPattern) -> str:
    """Say a pattern's cycle in order, e.g. "Breathe in for 4 s, hold for 7 s, ..."."""
    said = ", ".join(
        f"{_PHASE_WORDS[phase.kind]} for {phase.seconds:g} s" for phase in pattern.phases
    )
    return f"{said[:1].upper()}{said[1:]}."


#: The cited pattern each intent breathes, by catalogue id. An intent without one gets no
#: breathing segment: no cited pattern is matched to energy, for example.
_INTENT_PATTERNS: dict[str, CitedBreathPattern] = {
    "relaxation": CITED_PATTERNS["coherence"],
    "focus": CITED_PATTERNS["box"],
    "sleep": CITED_PATTERNS["relaxation_478"],
    "stress_relief": CITED_PATTERNS["physiological_sigh"],
}

_VISUALIZATION_THEMES: dict[str, list[str]] = {
    "relaxation": ["floating on calm water", "warm sunlight", "peaceful garden", "mountain lake"],
    "focus": ["crystal clarity", "laser beam", "still water", "single candle flame"],
    "sleep": ["soft clouds", "starry night", "gentle waves", "cozy warmth"],
    "creativity": ["infinite space", "colours dancing", "flowing river", "morphing shapes"],
    "energy": ["rising sun", "electric current", "wind in sails", "mountain summit"],
}

_DEFAULT_FREQUENCIES: dict[str, dict[str, float]] = {
    "relaxation": {"carrier": 136.1, "binaural": 10.0, "isochronic": 8.0},
    "focus": {"carrier": 256.0, "binaural": 15.0, "isochronic": 14.0},
    "sleep": {"carrier": 110.0, "binaural": 3.0, "isochronic": 2.5},
    "meditation": {"carrier": 432.0, "binaural": 6.0, "isochronic": 5.0},
    "creativity": {"carrier": 285.0, "binaural": 7.5, "isochronic": 7.0},
    "energy": {"carrier": 396.0, "binaural": 18.0, "isochronic": 16.0},
    "stress_relief": {"carrier": 174.0, "binaural": 9.0, "isochronic": 8.0},
    "deep_work": {"carrier": 320.0, "binaural": 16.0, "isochronic": 15.0},
    "recovery": {"carrier": 144.0, "binaural": 4.0, "isochronic": 3.5},
    "exploration": {"carrier": 210.0, "binaural": 11.0, "isochronic": 10.0},
}

_LOCK = RLock()
_content_store: dict[str, dict[str, Any]] = {}
_active_sessions: dict[str, dict[str, Any]] = {}


PreferenceValue = bool | int | float | Annotated[str, Field(max_length=256)]
"""A flat preference or feedback value; nested structures are not stored."""


class BiometricContext(BaseModel):
    """Values the client reports; nothing here measures them."""

    heart_rate: float | None = Field(None, ge=30.0, le=200.0)
    hrv: float | None = Field(None, ge=0.0, le=300.0)
    coherence: float | None = Field(None, ge=0.0, le=1.0)
    breath_rate: float | None = Field(None, ge=4.0, le=30.0)
    eeg_alpha_power: float | None = Field(None, ge=0.0, le=100.0)
    eeg_theta_power: float | None = Field(None, ge=0.0, le=100.0)
    eeg_gamma_power: float | None = Field(None, ge=0.0, le=100.0)
    stress_index: float | None = Field(None, ge=0.0, le=100.0)
    relaxation_index: float | None = Field(None, ge=0.0, le=100.0)


class ContentGenerationRequest(BaseModel):
    """One script request."""

    model_config = ConfigDict(allow_inf_nan=False)
    intent: SessionIntent
    content_type: ContentType = ContentType.GUIDED_MEDITATION
    duration_minutes: float = Field(20.0, ge=5.0, le=120.0)
    biometric_context: BiometricContext | None = None
    user_preferences: Annotated[dict[str, PreferenceValue], Field(max_length=32)] | None = None
    include_breathing: bool = True
    include_visualization: bool = True
    voice_style: str = Field("calm", max_length=64)
    pacing: str = Field("moderate", max_length=64)


class RealTimeAdaptation(BaseModel):
    """Client-reported biometric values and segment cursor for a real-time adjustment check."""

    model_config = ConfigDict(allow_inf_nan=False)
    session_id: str
    biometric_context: BiometricContext
    current_segment: int = 0
    time_elapsed_seconds: float = 0.0


class DynamicMixRequest(BaseModel):
    """Session intent and client-reported biometric values for catalogue mix weighting."""

    intent: SessionIntent
    biometric_context: BiometricContext


class SessionStartQuery(BaseModel):
    """Identifier of an owned generated script from which to open a session."""

    content_id: str


class SessionCompleteBody(BaseModel):
    """What the caller says about the session that just ended."""

    model_config = ConfigDict(allow_inf_nan=False)
    feedback: Annotated[dict[str, PreferenceValue], Field(max_length=32)] | None = None


def _detect_state(bio: BiometricContext | None) -> BiometricState:
    if bio is None:
        return BiometricState.UNKNOWN
    if bio.stress_index is not None and bio.stress_index > 70:
        return BiometricState.STRESSED
    if bio.coherence is not None and bio.coherence > 0.8:
        return BiometricState.FLOW
    if bio.hrv is not None and bio.hrv < 30:
        return BiometricState.ANXIOUS
    if bio.eeg_alpha_power is not None and bio.eeg_alpha_power > 60:
        return BiometricState.RELAXED
    if bio.eeg_theta_power is not None and bio.eeg_theta_power > 60:
        return BiometricState.DROWSY
    if bio.eeg_gamma_power is not None and bio.eeg_gamma_power > 50:
        return BiometricState.FOCUSED
    if bio.relaxation_index is not None and bio.relaxation_index > 60:
        return BiometricState.CALM
    return BiometricState.ALERT


def _generate_script(
    intent: SessionIntent,
    duration_minutes: float,
    include_breathing: bool,
    include_visualization: bool,
    state: BiometricState,
) -> tuple[str, list[dict[str, Any]]]:
    opening_index = int(duration_minutes) % len(_MEDITATION_OPENINGS)
    opening = _MEDITATION_OPENINGS[opening_index]
    segments: list[dict[str, Any]] = [
        {
            "index": 0,
            "type": "opening",
            "text": opening,
            "duration_seconds": 30.0,
            "adaptation_point": False,
        }
    ]
    if include_breathing and intent.value in _INTENT_PATTERNS:
        pattern = _INTENT_PATTERNS[intent.value]
        segments.append(
            {
                "index": 1,
                "type": "breathing",
                "text": _spoken(pattern),
                "duration_seconds": 60.0,
                "adaptation_point": True,
                "pattern": _script_pattern(pattern),
            }
        )
    if include_visualization and intent.value in _VISUALIZATION_THEMES:
        themes = _VISUALIZATION_THEMES[intent.value]
        theme = themes[int(duration_minutes) % len(themes)]
        segments.append(
            {
                "index": len(segments),
                "type": "visualization",
                "text": f"Picture yourself immersed in {theme}. Let it fill your awareness.",
                "duration_seconds": 90.0,
                "adaptation_point": True,
                "theme": theme,
            }
        )
    segments.append(
        {
            "index": len(segments),
            "type": "closing",
            "text": "When you are ready, gently return your awareness to the room.",
            "duration_seconds": 30.0,
            "adaptation_point": False,
        }
    )
    script = f"[{state.value}] " + " ".join(seg["text"] for seg in segments)
    return script, segments


def _audio_parameters(intent: SessionIntent) -> dict[str, Any]:
    freqs = _DEFAULT_FREQUENCIES.get(intent.value, _DEFAULT_FREQUENCIES["relaxation"])
    return dict(freqs)


def _breathing_guide(intent: SessionIntent, duration_minutes: float) -> dict[str, Any] | None:
    """Return the intent's cited pattern with its cycle length and whole cycles, or ``None``."""
    pattern = _INTENT_PATTERNS.get(intent.value)
    if pattern is None:
        return None
    cycle_seconds = pattern.cycle_seconds
    return {
        "pattern": _script_pattern(pattern),
        "cycle_seconds": cycle_seconds,
        "total_cycles": int((duration_minutes * 60) / cycle_seconds),
    }


def _visualization_prompts(intent: SessionIntent) -> list[str] | None:
    themes = _VISUALIZATION_THEMES.get(intent.value)
    if themes is None:
        return None
    return [f"Imagine {theme}" for theme in themes]


def forget_script_biometrics(user_id: str, db: Session) -> int:
    """Drop ``user_id``'s scripts labelled from biometrics and their sessions; returns how many.

    A script generated without a biometric context carries the ``unknown`` label and stays,
    as do sessions running it. Everything lives in process memory, so ``db`` is not needed.
    """
    del db
    unknown = BiometricState.UNKNOWN.value
    with _LOCK:
        labelled = [
            cid
            for cid, item in _content_store.items()
            if item["user_id"] == user_id and item["reported_state"] != unknown
        ]
        for cid in labelled:
            del _content_store[cid]
        running = [
            sid
            for sid, item in _active_sessions.items()
            if item["user_id"] == user_id and item["content_id"] in labelled
        ]
        for sid in running:
            del _active_sessions[sid]
    return len(labelled) + len(running)


def _owned_content(content_id: str, user_id: str) -> dict[str, Any]:
    """Return the caller's own generated content, else 404.

    A content id owned by another account is indistinguishable from a missing
    one, so a foreign caller cannot probe for its existence.
    """
    with _LOCK:
        content = _content_store.get(content_id)
    if content is None or content["user_id"] != user_id:
        raise HTTPException(404, "Content not found")
    return content


def _owned_session(session_id: str, user_id: str) -> dict[str, Any]:
    """Return the caller's own active session, else 404 (foreign == missing)."""
    with _LOCK:
        session = _active_sessions.get(session_id)
    if session is None or session["user_id"] != user_id:
        raise HTTPException(404, "Session not found")
    return session


# -----------------------------------------------------------------------------
# Routes
# -----------------------------------------------------------------------------


@router.post("/generate")
def generate_content(
    request: ContentGenerationRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Assemble a script; a biometric context needs the biometric choice."""
    if request.biometric_context is not None:
        require_biometric_choice(user_id)
    content_id = uuid.uuid4().hex[:16]
    state = _detect_state(request.biometric_context)
    script, segments = _generate_script(
        request.intent,
        request.duration_minutes,
        request.include_breathing,
        request.include_visualization,
        state,
    )
    audio_parameters = _audio_parameters(request.intent)
    audio_parameters["voice_style"] = request.voice_style
    audio_parameters["pacing"] = request.pacing
    adaptation_points = [i for i, seg in enumerate(segments) if seg.get("adaptation_point")]
    content = {
        "content_id": content_id,
        "user_id": user_id,
        "intent": request.intent.value,
        "content_type": request.content_type.value,
        "script": script,
        "segments": segments,
        "audio_parameters": audio_parameters,
        "breathing_guide": (
            _breathing_guide(request.intent, request.duration_minutes)
            if request.include_breathing
            else None
        ),
        "visualization_prompts": (
            _visualization_prompts(request.intent) if request.include_visualization else None
        ),
        "adaptation_points": adaptation_points,
        "estimated_duration_minutes": request.duration_minutes,
        "generated_at": datetime.now(UTC).isoformat(),
        "reported_state": state.value,
        "state_basis": STATE_BASIS,
        "method": SCRIPT_METHOD,
    }
    with _LOCK:
        held = sum(1 for c in _content_store.values() if c["user_id"] == user_id)
        if held >= MAX_CONTENT:
            raise HTTPException(409, f"At most {MAX_CONTENT} generated scripts may be held")
        _content_store[content_id] = content
    return content


@router.post("/adapt")
def adapt_in_realtime(
    request: RealTimeAdaptation,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Suggest an adjustment from the reported values; needs the biometric choice."""
    require_biometric_choice(user_id)
    session = _owned_session(request.session_id, user_id)
    state = _detect_state(request.biometric_context)
    recommendation = "No change suggested for the reported values."
    audio_adjustment: dict[str, Any] | None = None
    bio = request.biometric_context
    if bio.stress_index is not None and bio.stress_index > 60:
        audio_adjustment = {
            "action": "deepen_relaxation",
            "binaural_target": 6.0,
            "volume_adjustment": -0.1,
            "add_nature_sounds": True,
        }
        recommendation = (
            "Reported stress index above 60; suggesting a slower beat and lower volume."
        )
    elif bio.coherence is not None and bio.coherence > 0.7:
        audio_adjustment = {"action": "maintain_flow", "keep_current": True}
        recommendation = "Reported coherence above 0.7; suggesting no change."
    breathing_adjustment: dict[str, Any] | None = None
    if bio.breath_rate is not None and bio.breath_rate > 16:
        breathing_adjustment = {
            "extend_exhale": True,
            "new_pattern": {"inhale": 4, "hold": 2, "exhale": 8, "pause": 2},
            "prompt": "Let's slow down the breath together.",
        }
    next_segment_script: str | None = None
    content = session.get("content")
    if (
        content
        and request.current_segment < len(content["segments"]) - 1
        and state == BiometricState.STRESSED
    ):
        next_segment_script = (
            "I notice some tension. That is completely okay. Let us take a moment to release "
            "it together. Breathe deeply and let your shoulders drop."
        )
    return {
        "session_id": request.session_id,
        "next_segment_script": next_segment_script,
        "breathing_adjustment": breathing_adjustment,
        "audio_adjustment": audio_adjustment,
        "recommendation": recommendation,
        "applied": False,
        "reported_state": state.value,
        "state_basis": STATE_BASIS,
    }


@router.post("/dynamic-mix")
def dynamic_mix(
    request: DynamicMixRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Weight the mix layers from the reported values; needs the biometric choice."""
    require_biometric_choice(user_id)
    frequencies = _audio_parameters(request.intent)
    state = _detect_state(request.biometric_context)
    layer_weights = {
        "carrier": 0.7,
        "binaural": 0.5,
        "isochronic": 0.3,
        "nature": 0.2,
        "ambient": 0.15,
    }
    if state == BiometricState.STRESSED:
        layer_weights["nature"] = 0.4
        layer_weights["binaural"] = 0.6
        layer_weights["isochronic"] = 0.2
    elif state == BiometricState.FOCUSED:
        layer_weights["binaural"] = 0.7
        layer_weights["nature"] = 0.1
    elif state == BiometricState.DROWSY and request.intent != SessionIntent.SLEEP:
        layer_weights["isochronic"] = 0.5
        frequencies["binaural"] = 14.0
    volume_adjustments = {"master": 1.0, "carrier": 0.8, "binaural": 0.6, "ambient": 0.3}
    coherence = request.biometric_context.coherence
    if coherence is not None and coherence > 0.7:
        volume_adjustments["master"] = 0.9
    reasoning = (
        f"Reported state {state.value}; the catalogue entry for {request.intent.value} is "
        f"{frequencies['binaural']} Hz beat on a {frequencies['carrier']} Hz carrier."
    )
    return {
        "recommended_carrier": frequencies["carrier"],
        "recommended_binaural": frequencies["binaural"],
        "recommended_isochronic": frequencies.get("isochronic"),
        "volume_adjustments": volume_adjustments,
        "layer_weights": layer_weights,
        "reasoning": reasoning,
        "reported_state": state.value,
        "state_basis": STATE_BASIS,
        "method": "frequency_catalogue",
        "basis": (
            "Carrier, beat and layer weights are catalogue design values per intent, "
            "adjusted by the threshold rule above; none is fitted to the person."
        ),
    }


@router.get("/content/{content_id}")
def get_content(content_id: str, user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return one generated script owned by the authenticated caller."""
    return _owned_content(content_id, user_id)


@router.post("/session/start")
def start_session(
    payload: SessionStartQuery,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Open an active process-memory session on one of the caller's generated scripts."""
    with _LOCK:
        content = _owned_content(payload.content_id, user_id)
        open_sessions = sum(1 for s in _active_sessions.values() if s["user_id"] == user_id)
        if open_sessions >= MAX_SESSIONS:
            raise HTTPException(409, f"At most {MAX_SESSIONS} sessions may be open at once")
        session_id = uuid.uuid4().hex[:16]
        _active_sessions[session_id] = {
            "content_id": payload.content_id,
            "content": content,
            "user_id": user_id,
            "started_at": datetime.now(UTC).isoformat(),
            "current_segment": 0,
            "adaptations_applied": [],
        }
    return {
        "session_id": session_id,
        "content_id": payload.content_id,
        "status": "started",
        "first_segment": content["segments"][0] if content["segments"] else None,
        "audio_parameters": content["audio_parameters"],
    }


@router.post("/session/{session_id}/complete")
def complete_session(
    session_id: str,
    body: SessionCompleteBody | None = None,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Require consent for nonempty feedback before consuming the caller's session."""
    if body and body.feedback:
        require_biometric_choice(user_id)
    with _LOCK:
        session = _owned_session(session_id, user_id)
        _active_sessions.pop(session_id, None)
    try:
        started = datetime.fromisoformat(session["started_at"])
        duration_minutes = (datetime.now(UTC) - started).total_seconds() / 60.0
    except (KeyError, ValueError):
        duration_minutes = 0.0
    return {
        "session_id": session_id,
        "status": "completed",
        "duration_minutes": round(duration_minutes, 3),
        "segments_completed": session.get("current_segment", 0) + 1,
        "adaptations_applied": len(session.get("adaptations_applied", [])),
        "feedback_received": bool(body and body.feedback),
    }


@router.get("/templates")
def get_templates() -> dict[str, Any]:
    """List available session intents, script types, voice styles, and pacing options."""
    return {
        "intents": [i.value for i in SessionIntent],
        "content_types": [c.value for c in ContentType],
        "voice_styles": ["calm", "warm", "neutral", "energetic"],
        "pacing_options": ["slow", "moderate", "fast"],
        "duration_range": {"min": 5, "max": 120},
        "features": {
            "breathing_guides": True,
            "visualizations": True,
            "real_time_adaptation": True,
            "dynamic_audio_mixing": True,
        },
    }


@router.get("/state-mapping")
def get_state_mapping() -> dict[str, Any]:
    """Return the product threshold rules mapping client-reported values to state labels."""
    return {
        "states": [s.value for s in BiometricState],
        "detection_criteria": {
            BiometricState.STRESSED.value: "stress_index > 70",
            BiometricState.FLOW.value: "coherence > 0.8",
            BiometricState.ANXIOUS.value: "hrv < 30",
            BiometricState.RELAXED.value: "eeg_alpha_power > 60",
            BiometricState.DROWSY.value: "eeg_theta_power > 60",
            BiometricState.FOCUSED.value: "eeg_gamma_power > 50",
            BiometricState.CALM.value: "relaxation_index > 60",
        },
    }


def erase_user_data(user_id: str) -> int:
    """Erase ``user_id``'s remaining non-biometric scripts and active sessions."""
    removed = 0
    with _LOCK:
        owned_content = [
            cid for cid, item in _content_store.items() if item.get("user_id") == user_id
        ]
        for cid in owned_content:
            del _content_store[cid]
            removed += 1
        owned_sessions = [
            sid for sid, item in _active_sessions.items() if item.get("user_id") == user_id
        ]
        for sid in owned_sessions:
            del _active_sessions[sid]
            removed += 1
    return removed
