# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocols
"""REST endpoints for clinical protocols (gamma, vagus, HRV, tinnitus) — ORM-backed.

The four ``/…/generate`` routes are queued audio generators: they require an
``Idempotency-Key``, reserve one ``audio_generations`` unit through the durable render
queue and return a 44.1 kHz WAV rendered block by block
(:mod:`fluctara.protocols.protocol_generator_audio`).
"""

from __future__ import annotations

from copy import deepcopy
from typing import Annotated, Any, Literal, Protocol

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    model_validator,
)

from fluctara.api.v1.audio_accounting import AudioResourceRoute
from fluctara.api.v1.audio_render_queue import RenderedStreamResponse, estimated_output_bytes
from fluctara.api.v1.deps import ListLimit, get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.audio.block_render import frame_count
from fluctara.audio.pcm_stream import PcmWavStream
from fluctara.audio.rhythm_delivery import CARRIER_MAX_HZ, CARRIER_MIN_HZ, DEFAULT_CARRIER_HZ
from fluctara.db.deps import Session, get_db
from fluctara.protocols.tinnitus_modes import NEUROMODULATION_REFUSAL, WITHDRAWN_TINNITUS_MODE

router = APIRouter(prefix="/api/v1/protocols", tags=["protocols"])

#: Sample rate of every generated protocol render.
GENERATOR_SAMPLE_RATE = 44_100
#: Longest admitted generated render, matching the other queued audio generators.
MAX_GENERATE_SECONDS = 3600.0
#: Ordered built-in clinical protocol identifiers advertised by ``GET /types``.
BUILTIN_PROTOCOL_TYPES: tuple[str, ...] = (
    "gamma",
    "vagus",
    "hrv",
    "tinnitus",
    "iaf",
    "theta_gamma",
    "ans",
    "breath_pacer",
)
#: Accepted built-in clinical protocol identifier literal.
ProtocolType = Literal[
    "gamma",
    "vagus",
    "hrv",
    "tinnitus",
    "iaf",
    "theta_gamma",
    "ans",
    "breath_pacer",
]
#: Accepted cited breathing pattern identifier literal for ``POST /breath/start``.
BreathPatternId = Literal[
    "coherence",
    "box",
    "relaxation_478",
    "physiological_sigh",
]

_SUPPLEMENTAL_PROTOCOL_INFO: dict[str, dict[str, Any]] = {
    "iaf": {
        "name": "Individual Alpha Frequency Personalisation",
        "duration_minutes": 20,
        "references": [
            "Klimesch, Brain Res. Rev. 1999",
            "Grandy et al., Psychophysiology 2013",
        ],
    },
    "theta_gamma": {
        "name": "Theta-Gamma Phase-Amplitude Coupling",
        "duration_minutes": 20,
        "references": [
            "Canolty et al., Science 2006",
            "Tort et al., J. Neurophysiol. 2010",
        ],
    },
    "ans": {
        "name": "Autonomic Nervous System Targeting",
        "duration_minutes": 20,
        "references": ["Lehrer & Gevirtz, Front. Psychol. 2014"],
    },
    "breath_pacer": {
        "name": "HRV Resonance Breath Pacer",
        "duration_minutes": 10,
        "references": ["Lehrer et al., Appl. Psychophysiol. Biofeedback 2000"],
    },
}


class _ProtocolSessionStore(Protocol):
    """ORM session-store operations used without importing the storage layer eagerly."""

    def get_protocol_info(self, protocol_type: str) -> dict[str, Any]:
        """Return metadata for a built-in protocol type."""
        ...

    def start_session(
        self,
        protocol_type: str,
        config: dict[str, Any] | None = None,
        owner: str | None = None,
    ) -> dict[str, Any]:
        """Create and persist a protocol session owned by ``owner``."""
        ...

    def stop_session(self, session_id: str, owner: str | None = None) -> dict[str, Any] | None:
        """Stop ``owner``'s protocol session, or return ``None`` if absent."""

    def list_sessions(self, limit: int = 20, owner: str | None = None) -> list[dict[str, Any]]:
        """List up to ``limit`` protocol sessions owned by ``owner``."""
        ...


class _TemplateSessions(Protocol):
    """Store-backed guided template-session operations used by the routes."""

    def start(self, protocol_id: str, user_id: str) -> dict[str, Any]:
        """Start and persist a template session for ``user_id``."""
        ...

    def get(self, session_id: str, owner: str) -> dict[str, Any]:
        """Return ``owner``'s template session."""
        ...

    def advance(self, session_id: str, owner: str) -> dict[str, Any]:
        """Advance ``owner``'s template session to its next phase."""
        ...

    def stop(self, session_id: str, owner: str) -> dict[str, Any]:
        """Stop ``owner``'s template session."""
        ...


def _engine(db: Session = Depends(get_db)) -> _ProtocolSessionStore:
    """Request-scoped ORM-backed clinical protocol session store."""
    from fluctara.protocols.orm_sessions import ORMProtocolSessionStore

    return ORMProtocolSessionStore(db=db)


def _template_sessions(db: Session = Depends(get_db)) -> _TemplateSessions:
    """Store-backed template-session lifecycle for this request (persistence
    import deferred so importing the route does not pull in the DB layer)."""
    from fluctara.protocols.template_persistence import PersistedTemplateSessions

    return PersistedTemplateSessions(db)


class _GenerateRequest(BaseModel):
    """Duration shared by every generated protocol render."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    duration_s: float = Field(30.0, gt=0, le=MAX_GENERATE_SECONDS)


class GammaRequest(_GenerateRequest):
    """Parameters of a 40 Hz gamma render."""

    carrier_frequency: float = Field(250.0, ge=20.0, le=16000.0)
    modulation_depth: float = Field(0.8, ge=0.0, le=1.0)
    include_binaural: StrictBool = True


class VagusRequest(_GenerateRequest):
    """Parameters of a vagal stimulation render."""

    mode: Literal["ssp_inspired", "low_frequency", "anti_stress", "anti_inflammatory"] = (
        "ssp_inspired"
    )
    intensity: float = Field(0.7, gt=0.0, le=1.0)
    carrier_hz: int = Field(
        DEFAULT_CARRIER_HZ,
        ge=CARRIER_MIN_HZ,
        le=CARRIER_MAX_HZ,
        description="Audible carrier of the rhythm in whole hertz.",
    )
    delivery: Literal["amplitude_modulation", "binaural"] = Field(
        "amplitude_modulation",
        description="Rhythm as loudness modulation (mono) or as the L/R difference (stereo).",
    )


class HRVRequest(_GenerateRequest):
    """Parameters of a breathing-pacer render."""

    breathing_rate: float = Field(6.0, ge=3.0, le=12.0)


class TinnitusRequest(_GenerateRequest):
    """Parameters of a tinnitus sound render."""

    protocol: Literal["notched_music", "residual_inhibition", "masking", "neuromodulation"] = (
        "notched_music"
    )
    tinnitus_frequency: float = Field(4000.0, ge=250.0, le=16000.0)
    notch_width: float = Field(500.0, ge=50.0, le=2000.0)

    @model_validator(mode="after")
    def _notch_above_zero(self) -> TinnitusRequest:
        """Refuse the withdrawn neuromodulation mode and a notch reaching down to 0 Hz.

        The mode is refused with its reason; only notched noise has a notch.
        """
        if self.protocol == WITHDRAWN_TINNITUS_MODE:
            raise ValueError(NEUROMODULATION_REFUSAL)
        if self.protocol == "notched_music" and self.tinnitus_frequency - self.notch_width / 2 <= 0:
            raise ValueError("the notch tinnitus_frequency ± notch_width / 2 must stay above 0 Hz")
        return self


class SessionStartRequest(BaseModel):
    """Select a built-in protocol type and optional JSON settings for a session."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    protocol_type: ProtocolType
    config: dict[str, JsonValue] | None = None


class TemplateAudioBody(BaseModel):
    """Render options of a protocol template; the template itself is named in the path."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    duration_s: float | None = Field(
        default=None, gt=0, le=3600, description="Seconds; omitted, the template's own length."
    )
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16
    amplitude_scale: float = Field(1.0, ge=0.0, le=1.0)


class TemplateAudioRequest(TemplateAudioBody):
    """A template render as queued: the path's template id with its render options."""

    protocol_id: str

    @model_validator(mode="after")
    def _renderable(self) -> TemplateAudioRequest:
        """Refuse a render with an empty phase or beyond the 4 GiB WAV size limit."""
        from fluctara.protocols.templates import protocol_template_wav_bytes

        try:
            protocol_template_wav_bytes(
                self.protocol_id,
                duration_s=self.duration_s,
                sample_rate=self.sample_rate,
                bit_depth=self.bit_depth,
            )
        except KeyError:
            # An unknown id is answered with 404 before validation reaches here.
            raise ValueError("unknown protocol template") from None
        return self


# --- Audio generation (queued; rendered block by block) ---


def _generated_wav_bytes(req: _GenerateRequest) -> int:
    """Return the exact WAV size of a generated render: 44 bytes plus 4 per frame.

    Every render is written as 16-bit stereo; mono sound fills both channels.
    """
    return 44 + frame_count(req.duration_s, GENERATOR_SAMPLE_RATE) * 4


def _generated_wav(
    stream: PcmWavStream, name: str, duration_s: float, *, carrier_hz: float | None = None
) -> RenderedStreamResponse:
    """Return a measured protocol render that a queue worker seals block by block.

    A tonal render names its ``carrier_hz``; the response then carries the carrier and its
    measured level (:func:`fluctara.audio.carrier_level.carrier_level_dbfs`) as
    ``X-Fluctara-Carrier-Hz`` and ``X-Fluctara-Carrier-Level-dBFS``, so a player can target a
    level above the listener's hearing threshold. A silent render reports ``silent``.
    """
    headers = {"Content-Disposition": f"attachment; filename=protocol_{name}_{duration_s}s.wav"}
    if carrier_hz is not None:
        from fluctara.audio.carrier_level import carrier_level_dbfs

        level = carrier_level_dbfs(stream)
        headers["X-Fluctara-Carrier-Hz"] = f"{carrier_hz:g}"
        headers["X-Fluctara-Carrier-Level-dBFS"] = "silent" if level is None else f"{level:.2f}"
    return RenderedStreamResponse(
        stream.iter_bytes(),
        media_type="audio/wav",
        content_length=stream.content_length,
        headers=headers,
    )


@estimated_output_bytes(_generated_wav_bytes)
def generate_gamma(req: GammaRequest) -> RenderedStreamResponse:
    """Generate a 40 Hz gamma-entrainment WAV."""
    from fluctara.protocols.protocol_generator_audio import render_gamma

    stream = render_gamma(
        duration_seconds=req.duration_s,
        carrier_frequency=req.carrier_frequency,
        modulation_depth=req.modulation_depth,
        include_binaural=req.include_binaural,
        sample_rate=GENERATOR_SAMPLE_RATE,
    )
    return _generated_wav(stream, "gamma", req.duration_s, carrier_hz=req.carrier_frequency)


@estimated_output_bytes(_generated_wav_bytes)
def generate_vagus(req: VagusRequest) -> RenderedStreamResponse:
    """Generate a vagal stimulation WAV."""
    from fluctara.protocols.protocol_generator_audio import render_vagus

    stream = render_vagus(
        duration_seconds=req.duration_s,
        mode=req.mode,
        intensity=req.intensity,
        carrier_hz=req.carrier_hz,
        delivery=req.delivery,
        sample_rate=GENERATOR_SAMPLE_RATE,
    )
    name = f"vagus_{req.mode}_{req.carrier_hz}hz_{req.delivery}"
    return _generated_wav(stream, name, req.duration_s, carrier_hz=req.carrier_hz)


@estimated_output_bytes(_generated_wav_bytes)
def generate_hrv(req: HRVRequest) -> RenderedStreamResponse:
    """Generate a breathing-pacer WAV for HRV coherence training."""
    from fluctara.protocols.protocol_generator_audio import render_hrv_guide

    stream = render_hrv_guide(
        duration_seconds=req.duration_s,
        breathing_rate=req.breathing_rate,
        sample_rate=GENERATOR_SAMPLE_RATE,
    )
    return _generated_wav(stream, "hrv", req.duration_s)


@estimated_output_bytes(_generated_wav_bytes)
def generate_tinnitus(req: TinnitusRequest) -> RenderedStreamResponse:
    """Generate a tinnitus sound WAV."""
    from fluctara.protocols.protocol_generator_audio import render_tinnitus

    stream = render_tinnitus(
        duration_seconds=req.duration_s,
        protocol=req.protocol,
        tinnitus_frequency=req.tinnitus_frequency,
        notch_width=req.notch_width,
        sample_rate=GENERATOR_SAMPLE_RATE,
    )
    return _generated_wav(stream, f"tinnitus_{req.protocol}", req.duration_s)


for _path, _endpoint, _summary in (
    ("/gamma/generate", generate_gamma, "Generate a 40 Hz gamma protocol"),
    ("/vagus/generate", generate_vagus, "Generate a vagus-nerve protocol"),
    ("/hrv/generate", generate_hrv, "Generate an HRV-coherence protocol"),
    ("/tinnitus/generate", generate_tinnitus, "Generate a tinnitus protocol"),
):
    router.add_api_route(
        _path,
        _endpoint,
        methods=["POST"],
        summary=_summary,
        route_class_override=AudioResourceRoute,
    )


# --- Protocol info & types (ORM engine has the same data) ---


@router.get("/info/{protocol_type}", summary="Get protocol info")
def protocol_info(
    protocol_type: str,
    eng: _ProtocolSessionStore = Depends(_engine),
) -> Any:
    """Return metadata for one built-in protocol type, or 404 if unknown."""
    supplemental = _SUPPLEMENTAL_PROTOCOL_INFO.get(protocol_type)
    if supplemental is not None:
        return deepcopy(supplemental)
    info = eng.get_protocol_info(protocol_type)
    if "error" in info:
        raise HTTPException(404, "Protocol type not found")
    return info


@router.get("/types", summary="List protocol types")
def list_protocol_types() -> Any:
    """List the built-in protocol types."""
    return {"types": list(BUILTIN_PROTOCOL_TYPES)}


# --- Pre-built phase-scheduled audio templates ---


def _template_with_digest(protocol: dict[str, Any]) -> dict[str, Any]:
    """Attach ``template_sha256`` to a protocol-template payload."""
    from fluctara.protocols.templates import protocol_template_sha256

    return {
        **protocol,
        "template_sha256": protocol_template_sha256(str(protocol["id"])),
    }


@router.get("/templates", summary="List templates")
def list_templates() -> Any:
    """List the available protocol templates."""
    from fluctara.protocols.templates import list_protocol_templates

    protocols = [_template_with_digest(item) for item in list_protocol_templates()]
    return {"protocols": protocols, "total": len(protocols)}


@router.get("/templates/categories", summary="List template categories")
def list_template_categories() -> Any:
    """List the protocol-template categories."""
    from fluctara.protocols.templates import list_protocol_categories

    return {"categories": list_protocol_categories()}


@router.get("/templates/popular", summary="List popular templates")
def list_popular_templates(limit: Annotated[int, Query(ge=1, le=50)] = 10) -> Any:
    """List the most-used protocol templates (1–50 results)."""
    from fluctara.protocols.templates import list_popular_protocol_templates

    protocols = [_template_with_digest(item) for item in list_popular_protocol_templates(limit)]
    return {"protocols": protocols, "total": len(protocols)}


@router.get("/templates/search", summary="Search templates")
def search_templates(q: Annotated[str, Query(min_length=1, max_length=128)]) -> Any:
    """Full-text search across protocol templates using a non-blank query."""
    from fluctara.protocols.templates import search_protocol_templates

    cleaned = q.strip()
    if not cleaned:
        raise HTTPException(422, "Search query must not be blank")
    results = [_template_with_digest(item) for item in search_protocol_templates(cleaned)]
    return {"query": cleaned, "results": results, "total": len(results)}


@router.get("/templates/category/{category}", summary="List templates in a category")
def list_templates_by_category(category: str) -> Any:
    """List protocol templates within one category."""
    from fluctara.protocols.templates import (
        list_protocol_categories,
        list_protocol_templates_by_category,
    )

    protocols = [
        _template_with_digest(item) for item in list_protocol_templates_by_category(category)
    ]
    known_categories = {item["id"] for item in list_protocol_categories()}
    if category not in known_categories:
        raise HTTPException(404, "Protocol template category not found")
    return {"category": category, "protocols": protocols, "total": len(protocols)}


@router.get("/templates/{protocol_id}", summary="Get a template")
def get_template(protocol_id: str) -> Any:
    """Fetch one protocol template by id."""
    from fluctara.protocols.templates import get_protocol_template

    protocol = get_protocol_template(protocol_id)
    if protocol is None:
        raise HTTPException(404, "Protocol template not found")
    return _template_with_digest(protocol)


@router.post("/templates/{protocol_id}/session/start", summary="Start a template session")
def start_template_session(
    protocol_id: str,
    user_id: str = Depends(get_current_user_id),
    sessions: _TemplateSessions = Depends(_template_sessions),
) -> Any:
    """Begin a guided session from a protocol template."""
    try:
        return sessions.start(protocol_id, user_id)
    except KeyError as exc:
        raise HTTPException(404, "Protocol template not found") from exc


@router.post("/session/start/{protocol_id}", summary="Start a session by protocol id")
def start_template_session_standalone_shape(
    protocol_id: str,
    user_id: str = Depends(get_current_user_id),
    sessions: _TemplateSessions = Depends(_template_sessions),
) -> Any:
    """Begin a session directly from a protocol id."""
    try:
        return sessions.start(protocol_id, user_id)
    except KeyError as exc:
        raise HTTPException(404, "Protocol template not found") from exc


@router.get("/templates/session/{session_id}", summary="Get a session")
@router.get("/session/{session_id}", summary="Get a session")
def get_template_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    sessions: _TemplateSessions = Depends(_template_sessions),
) -> Any:
    """Return the state of a running protocol session (the caller's own)."""
    try:
        return sessions.get(session_id, owner=user_id)
    except KeyError as exc:
        raise HTTPException(404, "Protocol template session not found") from exc


@router.post("/templates/session/{session_id}/next", summary="Advance a session")
@router.post("/session/{session_id}/next", summary="Advance a session")
def advance_template_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    sessions: _TemplateSessions = Depends(_template_sessions),
) -> Any:
    """Move the caller's own protocol session to its next phase."""
    try:
        return sessions.advance(session_id, owner=user_id)
    except KeyError as exc:
        raise HTTPException(404, "Protocol template session not found") from exc


@router.post("/templates/session/{session_id}/stop", summary="Stop a session")
@router.post("/session/{session_id}/stop", summary="Stop a session")
def stop_template_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    sessions: _TemplateSessions = Depends(_template_sessions),
) -> Any:
    """Stop the caller's own running protocol session."""
    try:
        return sessions.stop(session_id, owner=user_id)
    except KeyError as exc:
        raise HTTPException(404, "Protocol template session not found") from exc


def _template_audio_request(protocol_id: str, body: TemplateAudioBody) -> TemplateAudioRequest:
    """Bind the path's template id to the render options, answering 404 for an unknown id."""
    from pydantic import ValidationError

    from fluctara.protocols.templates import PROTOCOL_TEMPLATES

    if protocol_id not in PROTOCOL_TEMPLATES:
        raise HTTPException(404, "Protocol template not found")
    try:
        return TemplateAudioRequest(protocol_id=protocol_id, **body.model_dump())
    except ValidationError as exc:
        raise HTTPException(422, exc.errors(include_url=False, include_context=False)) from exc


def _template_wav_bytes(req: TemplateAudioRequest) -> int:
    """Return the exact WAV size of a template render."""
    from fluctara.protocols.templates import protocol_template_wav_bytes

    return protocol_template_wav_bytes(
        req.protocol_id,
        duration_s=req.duration_s,
        sample_rate=req.sample_rate,
        bit_depth=req.bit_depth,
    )


@estimated_output_bytes(_template_wav_bytes)
def generate_template_audio(
    req: TemplateAudioRequest = Depends(_template_audio_request),
) -> RenderedStreamResponse:
    """Stream the phase-scheduled audio of a protocol template."""
    from fluctara.protocols.templates import protocol_template_stream

    stream = protocol_template_stream(
        req.protocol_id,
        duration_s=req.duration_s,
        sample_rate=req.sample_rate,
        bit_depth=req.bit_depth,
        amplitude_scale=req.amplitude_scale,
    )
    return RenderedStreamResponse(
        stream.iter_bytes(), media_type="audio/wav", content_length=stream.content_length
    )


router.add_api_route(
    "/templates/{protocol_id}/audio",
    generate_template_audio,
    methods=["POST"],
    summary="Generate template audio",
    route_class_override=AudioResourceRoute,
)


# --- IAF ---


#: Largest signal ``POST /iaf/from-eeg`` accepts (256 s at 256 Hz).
MAX_IAF_SAMPLES = 65536
#: Highest EEG sample rate accepted by ``/iaf/from-eeg`` and ``/theta-gamma/pac`` (Hz).
MAX_EEG_SAMPLE_RATE_HZ = 100_000.0
#: Non-boolean finite numeric input for EEG signal samples and parameters.
_StrictNumber = StrictFloat | StrictInt


class IAFEstimateRequest(BaseModel):
    """Inputs for age-and-trait IAF estimation (carries no biometric signal)."""

    model_config = ConfigDict(extra="forbid", strict=True)
    age: int = Field(ge=5, le=100)
    meditation_experience: bool = False
    cognitive_state: str = Field("resting", min_length=1, max_length=64)


class IAFFromEEGRequest(BaseModel):
    """Raw EEG signal (1–65 536 samples) and sample rate (0–100 000 Hz) for IAF detection."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    signal: list[_StrictNumber] = Field(..., min_length=1, max_length=MAX_IAF_SAMPLES)
    sample_rate: _StrictNumber = Field(256.0, gt=0.0, le=MAX_EEG_SAMPLE_RATE_HZ)


@router.post("/iaf/estimate", summary="Estimate individual alpha frequency")
def iaf_estimate(req: IAFEstimateRequest) -> Any:
    """Estimate a user's individual alpha frequency from inputs."""
    from dataclasses import asdict

    from fluctara.protocols.iaf import (
        CognitiveState,
        estimate_iaf,
        recommend,
    )

    traits = ["meditation_experienced"] if req.meditation_experience else None
    profile = estimate_iaf(req.age, traits)
    try:
        state = CognitiveState(req.cognitive_state)
        rec = asdict(recommend(profile, state))
    except ValueError:
        rec = None
    return {
        "iaf_hz": profile.iaf_hz,
        "bands": profile.bands,
        "recommendation": rec,
    }


@router.post("/iaf/from-eeg", summary="IAF from EEG")
def iaf_from_eeg(req: IAFFromEEGRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Estimate the individual alpha frequency from an EEG signal.

    The recording is biometric, so the estimate needs the explicit ``PUR-BIOMETRIC`` choice
    (:func:`require_biometric_choice`); nothing is kept.
    """
    require_biometric_choice(user_id)
    import numpy as np

    from fluctara.protocols.iaf import detect_iaf_from_eeg

    profile = detect_iaf_from_eeg(np.array(req.signal, dtype=float), float(req.sample_rate))
    return {
        "iaf_hz": profile.iaf_hz,
        "bands": profile.bands,
        "confidence": profile.confidence,
    }


# --- Theta-Gamma Coupling ---


MAX_PAC_SAMPLES = 65536
"""Largest signal ``POST /theta-gamma/pac`` accepts (256 s at 256 Hz)."""


class PACRequest(BaseModel):
    """Raw EEG signal (1–65 536 samples) and finite positive frequency settings for PAC."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    signal: list[_StrictNumber] = Field(..., min_length=1, max_length=MAX_PAC_SAMPLES)
    sample_rate: _StrictNumber = Field(256.0, gt=0.0, le=MAX_EEG_SAMPLE_RATE_HZ)
    theta_hz: _StrictNumber = Field(6.0, gt=0.0, le=MAX_EEG_SAMPLE_RATE_HZ / 2.0)
    gamma_hz: _StrictNumber = Field(40.0, gt=0.0, le=MAX_EEG_SAMPLE_RATE_HZ / 2.0)
    bandwidth: _StrictNumber = Field(2.0, gt=0.0, le=MAX_EEG_SAMPLE_RATE_HZ / 2.0)
    gamma_bandwidth: _StrictNumber | None = Field(
        None,
        gt=0.0,
        le=MAX_EEG_SAMPLE_RATE_HZ / 2.0,
        description=(
            "Gamma (amplitude) band half-width in Hz. Defaults to theta_hz + 4.0 Hz "
            "so modulation sidebands at gamma_hz +/- theta_hz remain inside the "
            "amplitude band; explicit values <= theta_hz are refused with 422."
        ),
    )

    @model_validator(mode="after")
    def _validate_gamma_sideband_width(self) -> PACRequest:
        """Ensure explicit gamma_bandwidth exceeds theta_hz to preserve PAC sidebands."""
        if self.gamma_bandwidth is not None and float(self.gamma_bandwidth) <= float(self.theta_hz):
            raise ValueError(
                "gamma_bandwidth must exceed theta_hz so modulation sidebands at "
                "gamma_hz +/- theta_hz remain inside the amplitude band"
            )
        return self


@router.post("/theta-gamma/pac", summary="Measure theta-gamma PAC")
def measure_pac(req: PACRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Measure theta-gamma phase-amplitude coupling of the caller's EEG signal.

    The signal is a reading, so the route needs a signed-in caller with the biometric choice;
    the demonstration lives at ``/theta-gamma/demo/pac``. ``bandwidth`` sets the theta phase
    half-width; ``gamma_bandwidth`` sets the gamma amplitude half-width and defaults to
    ``theta_hz + 4.0`` Hz so the ``gamma_hz +/- theta_hz`` modulation sidebands are preserved.
    """
    require_biometric_choice(user_id)
    from dataclasses import asdict

    import numpy as np

    from fluctara.protocols.theta_gamma import measure_pac

    theta_hz = float(req.theta_hz)
    gamma_hz = float(req.gamma_hz)
    bandwidth = float(req.bandwidth)
    gamma_bandwidth = (
        float(req.gamma_bandwidth)
        if req.gamma_bandwidth is not None
        else theta_hz + DEMO_PAC_BAND_MARGIN_HZ
    )
    result = measure_pac(
        np.array(req.signal, dtype=float),
        float(req.sample_rate),
        (theta_hz - bandwidth, theta_hz + bandwidth),
        (gamma_hz - gamma_bandwidth, gamma_hz + gamma_bandwidth),
    )
    return asdict(result)


DEMO_PAC_SAMPLE_RATE = 256.0
"""Sample rate of the theta–gamma demonstration's synthetic signal, in Hz."""
DEMO_PAC_SAMPLES = 1024
"""Samples in the demonstration's signal (four seconds)."""
DEMO_PAC_BAND_MARGIN_HZ = 4.0
"""Added to the theta frequency to give the half-bandwidth of both bands.

The gamma band must hold the modulation sidebands at gamma ± theta, so its half-width has to
exceed the theta frequency; the app's demonstration used the same width for both bands.
"""


class DemoPACRequest(BaseModel):
    """Generator settings for the theta–gamma demonstration; it carries no reading."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    theta_hz: float = Field(..., gt=0.0, le=12.0, description="Theta (phase) frequency")
    gamma_hz: float = Field(..., gt=0.0, le=100.0, description="Gamma (amplitude) frequency")
    coupling: float = Field(..., ge=0.0, le=1.0, description="Coupling strength 0–1")


@router.post("/theta-gamma/demo/pac", summary="Measure PAC of a synthetic signal")
def measure_demo_pac(
    req: DemoPACRequest, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Make a synthetic theta–gamma signal from the settings and measure its coupling.

    The server makes four seconds of signal at 256 Hz
    (:func:`fluctara.biometrics.demo_signals.coupled_theta_gamma`) and measures it with the
    same estimator as ``POST /theta-gamma/pac``, both bands ``theta_hz + 4`` Hz wide on either
    side. Nothing from the caller's body is received, so no choice is needed.
    """
    from dataclasses import asdict

    import numpy as np

    from fluctara.biometrics.demo_signals import coupled_theta_gamma
    from fluctara.protocols.theta_gamma import measure_pac

    del user_id
    signal = coupled_theta_gamma(
        req.theta_hz, req.gamma_hz, req.coupling, DEMO_PAC_SAMPLE_RATE, DEMO_PAC_SAMPLES
    )
    margin = req.theta_hz + DEMO_PAC_BAND_MARGIN_HZ
    result = measure_pac(
        np.array(signal),
        DEMO_PAC_SAMPLE_RATE,
        (req.theta_hz - margin, req.theta_hz + margin),
        (req.gamma_hz - margin, req.gamma_hz + margin),
    )
    return {"source": "synthetic", **asdict(result)}


@router.get("/theta-gamma/modes", summary="List theta-gamma modes")
def theta_gamma_modes() -> Any:
    """List the theta-gamma coupling modes."""
    from fluctara.protocols.theta_gamma import CONFIGS, CouplingMode

    return {"modes": {m.value: CONFIGS[m] for m in CouplingMode}}


# --- ANS ---


class ANSSelectRequest(BaseModel):
    """Non-negative HRV metrics and target goal for ANS protocol selection."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    rmssd_ms: _StrictNumber = Field(..., ge=0.0)
    sdnn_ms: _StrictNumber = Field(..., ge=0.0)
    lf_power: _StrictNumber = Field(..., ge=0.0)
    hf_power: _StrictNumber = Field(..., ge=0.0)
    goal: StrictStr = Field("balance", min_length=1, max_length=64)


@router.post("/ans/select", summary="Select an ANS protocol")
def ans_select(req: ANSSelectRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Select an autonomic-nervous-system protocol from the caller's HRV metrics.

    RMSSD, SDNN and the LF/HF powers are biometric, so the selection needs the explicit
    ``PUR-BIOMETRIC`` choice (:func:`require_biometric_choice`); nothing is kept.
    """
    require_biometric_choice(user_id)
    from dataclasses import asdict

    from fluctara.protocols.ans import HRVMetrics, select_protocol

    metrics = HRVMetrics(
        rmssd_ms=float(req.rmssd_ms),
        sdnn_ms=float(req.sdnn_ms),
        lf_power=float(req.lf_power),
        hf_power=float(req.hf_power),
    )
    result = select_protocol(metrics, req.goal)
    return asdict(result)


@router.get("/ans/protocols", summary="List ANS protocols")
def ans_protocols() -> Any:
    """List the autonomic-nervous-system protocols."""
    from dataclasses import asdict

    from fluctara.protocols.ans import PROTOCOLS

    return {"protocols": {k.value: asdict(v) for k, v in PROTOCOLS.items()}}


# --- Breath Pacer ---


class BreathStartRequest(BaseModel):
    """Select a cited breathing pattern to start a breath-pacer session."""

    model_config = ConfigDict(extra="forbid", strict=True)
    pattern: BreathPatternId = "coherence"


class BreathHRVRequest(BaseModel):
    """Positive finite inter-beat interval in milliseconds."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    ibi_ms: _StrictNumber = Field(..., gt=0.0)


@router.post("/breath/start", summary="Start a breath protocol")
def breath_start(
    req: BreathStartRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Begin a guided breathing protocol."""
    from dataclasses import asdict

    from fluctara.protocols.breath_pacer import BreathPacer

    bp = BreathPacer()
    session = bp.create_session(req.pattern, user_id=user_id)
    return asdict(session)


@router.get("/breath/patterns", summary="List breath patterns")
def breath_patterns() -> Any:
    """List the available breathing patterns."""
    from fluctara.protocols.breath_pacer import PATTERNS

    return {"patterns": PATTERNS}


# --- Session management (ORM-backed) ---


@router.post("/sessions/start", summary="Start a protocol session")
def start_session(
    req: SessionStartRequest,
    user_id: str = Depends(get_current_user_id),
    eng: _ProtocolSessionStore = Depends(_engine),
) -> Any:
    """Start a generic protocol session owned by the caller."""
    return eng.start_session(req.protocol_type, req.config, owner=user_id)


@router.post("/sessions/{session_id}/stop", summary="Stop a protocol session")
def stop_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: _ProtocolSessionStore = Depends(_engine),
) -> Any:
    """Stop the caller's own protocol session (a foreign id reads as not found)."""
    s = eng.stop_session(session_id, owner=user_id)
    if not s:
        raise HTTPException(404, "Session not found")
    return s


@router.get("/sessions", summary="List protocol sessions")
def list_sessions(
    limit: ListLimit = 20,
    user_id: str = Depends(get_current_user_id),
    eng: _ProtocolSessionStore = Depends(_engine),
) -> Any:
    """List the caller's protocol sessions."""
    return {"sessions": eng.list_sessions(limit, owner=user_id)}
