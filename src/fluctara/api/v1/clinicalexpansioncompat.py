# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Expansion Compatibility
"""Standalone-compatible Phase 40 clinical expansion routes.

The nine audio routes are queued generators: they require an ``Idempotency-Key``,
reserve one ``audio_generations`` unit through the durable render queue and answer like
``/api/v1/audio`` generators (200 with the WAV, 202 while rendering, 429 at capacity).
Every parameter, including a session's ``params``, is validated before admission. The
worker renders and seals each WAV block by block
(:mod:`fluctara.expansion.clinical_expansion_audio`). The status route is plain JSON.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator

from fluctara.api.v1.audio_accounting import AudioResourceRoute
from fluctara.api.v1.audio_render_queue import RenderedStreamResponse, estimated_output_bytes
from fluctara.api.v1.deps import get_current_user_id
from fluctara.audio.pcm_stream import PcmWavStream
from fluctara.expansion import clinical_expansion_audio as audio
from fluctara.expansion.clinical_expansion_audio import (
    MAX_PSYCHEDELIC_HOURS,
    AddictionType,
    PainType,
    PsychedelicSubstance,
)
from fluctara.expansion.clinical_expansion_compat import (
    ClinicalExpansionCompatService,
    get_clinical_expansion_compat_service,
)

router = APIRouter(prefix="/api/v3/clinical-expansion", tags=["clinical-expansion"])

Delivery = Literal["amplitude_modulation", "binaural"]
PainName = Literal[
    "chronic_general",
    "neuropathic",
    "inflammatory",
    "fibromyalgia",
    "migraine",
    "acute",
    "phantom",
    "cancer",
]
SubstanceName = Literal["psilocybin", "mdma", "lsd", "ketamine", "ayahuasca", "dmt"]
AddictionName = Literal["alcohol", "opioids", "stimulants", "nicotine", "cannabis", "behavioral"]
CueType = Literal["metronome", "drum", "tone"]
_DELIVERY_DESCRIPTION = (
    "The 7.83 Hz rhythm as loudness modulation (mono) or as the L/R difference (stereo)."
)


class _Bounded(BaseModel):
    """Request fields are finite; unknown keys of a session's params are ignored."""

    model_config = ConfigDict(allow_inf_nan=False, extra="ignore")


class PainManagementRequest(_Bounded):
    """Duration, pain type and intensity of a gate-control render."""

    duration_minutes: float = Field(30, ge=10, le=60)
    pain_type: PainName = "chronic_general"
    intensity: float = Field(5, ge=1, le=10)
    location: str = "general"


class EndorphinReleaseRequest(_Bounded):
    """Duration of an endorphin-release render."""

    duration_minutes: float = Field(20, ge=10, le=45)


class PsychedelicSessionRequest(_Bounded):
    """Substance, dose, setting, length and rhythm delivery of a psychedelic session."""

    substance: SubstanceName = "psilocybin"
    dose_level: Literal["micro", "low", "moderate", "high", "heroic"] = "moderate"
    duration_hours: float = Field(5, ge=1, le=MAX_PSYCHEDELIC_HOURS)
    setting: Literal["clinic", "retreat", "home"] = "clinic"
    delivery: Delivery = Field("amplitude_modulation", description=_DELIVERY_DESCRIPTION)


class PsychedelicIntegrationRequest(_Bounded):
    """Duration and rhythm delivery of a psychedelic integration render."""

    duration_minutes: float = Field(30, ge=15, le=60)
    delivery: Delivery = Field("amplitude_modulation", description=_DELIVERY_DESCRIPTION)


class AddictionSupportRequest(_Bounded):
    """Duration, addiction and protocol of an addiction-support render."""

    duration_minutes: float = Field(15, ge=5, le=30)
    addiction_type: AddictionName = "alcohol"
    protocol: Literal["craving_reduction", "neuroplasticity"] = "craving_reduction"


class PTSDSupportRequest(_Bounded):
    """Duration, protocol, intensity and grounding rhythm delivery of a PTSD-support render."""

    duration_minutes: float = Field(30, ge=10, le=60)
    protocol: Literal["vagal_toning", "grounding", "bilateral"] = "vagal_toning"
    intensity: Literal["gentle", "moderate"] = "gentle"
    delivery: Delivery = Field("amplitude_modulation", description=_DELIVERY_DESCRIPTION)


class SensoryRegulationRequest(_Bounded):
    """Sensory state and duration of a sensory-regulation render."""

    state: str = Field("overstimulated", pattern=r"^[A-Za-z0-9_-]{1,40}$")
    duration_minutes: float = Field(15, ge=5, le=30)


class GaitEntrainmentRequest(_Bounded):
    """Duration, cadences, cue and adaptivity of a gait-entrainment render."""

    duration_minutes: float = Field(20, ge=5, le=45)
    target_cadence: int = Field(100, ge=40, le=150)
    cue_type: CueType = "metronome"
    adaptive: bool = False
    starting_cadence: int = Field(80, ge=40, le=120)


class _SocialAnxietyParams(_Bounded):
    """Duration of a social-anxiety session."""

    duration_minutes: float = Field(10, ge=5, le=30)


class _CravingParams(_Bounded):
    """Duration and addiction of a craving-reduction session."""

    duration_minutes: float = Field(15, ge=5, le=30)
    addiction_type: AddictionName = "alcohol"


class _NeuroplasticityParams(_Bounded):
    """Duration of a neuroplasticity session."""

    duration_minutes: float = Field(20, ge=5, le=30)


class _VagalToningParams(_Bounded):
    """Duration and intensity of a vagal-toning session."""

    duration_minutes: float = Field(30, ge=10, le=60)
    intensity: Literal["gentle", "moderate"] = "gentle"


class _GroundingParams(_Bounded):
    """Duration and rhythm delivery of a grounding session."""

    duration_minutes: float = Field(10, ge=10, le=60)
    delivery: Delivery = "amplitude_modulation"


class _GaitParams(_Bounded):
    """Duration, cadence and cue of a steady gait session; ``cadence`` overrides the target."""

    duration_minutes: float = Field(20, ge=5, le=45)
    cadence: int | None = Field(None, ge=40, le=150)
    target_cadence: int = Field(100, ge=40, le=150)
    cue_type: CueType = "metronome"


class _AdaptiveGaitParams(_Bounded):
    """Duration and cadences of an adaptive gait session."""

    duration_minutes: float = Field(15, ge=5, le=45)
    target_cadence: int = Field(100, ge=40, le=150)
    starting_cadence: int = Field(80, ge=40, le=120)


_SESSION_PARAMS: dict[str, type[BaseModel]] = {
    "pain_management": PainManagementRequest,
    "endorphin_release": EndorphinReleaseRequest,
    "psychedelic_session": PsychedelicSessionRequest,
    "psychedelic_integration": PsychedelicIntegrationRequest,
    "craving_reduction": _CravingParams,
    "neuroplasticity": _NeuroplasticityParams,
    "vagal_toning": _VagalToningParams,
    "grounding": _GroundingParams,
    "sensory_regulation": SensoryRegulationRequest,
    "social_anxiety_support": _SocialAnxietyParams,
    "gait_entrainment": _GaitParams,
    "adaptive_gait": _AdaptiveGaitParams,
}


class ClinicalSessionRequest(BaseModel):
    """A clinical session type and the parameters that type reads."""

    clinical_type: Literal[
        "pain_management",
        "endorphin_release",
        "psychedelic_session",
        "psychedelic_integration",
        "craving_reduction",
        "neuroplasticity",
        "vagal_toning",
        "grounding",
        "sensory_regulation",
        "social_anxiety_support",
        "gait_entrainment",
        "adaptive_gait",
    ]
    params: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validated_params(self) -> ClinicalSessionRequest:
        """Validate the parameters the clinical type reads, completing defaults."""
        model = _SESSION_PARAMS[self.clinical_type]
        self.params = model.model_validate(self.params).model_dump()
        return self


def _service() -> ClinicalExpansionCompatService:
    """Return the process-wide clinical expansion service."""
    return get_clinical_expansion_compat_service()


def _rate() -> int:
    """Return the sample rate the service renders at."""
    return _service().sample_rate


def _wav_response(stream: PcmWavStream, filename: str) -> RenderedStreamResponse:
    """Return a measured WAV that a render worker seals block by block."""
    return RenderedStreamResponse(
        stream.iter_bytes(),
        media_type="audio/wav",
        content_length=stream.content_length,
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


def _queued(path: str, endpoint: Callable[..., RenderedStreamResponse]) -> None:
    """Register ``endpoint`` as a queued, accounted POST generator at ``path``."""
    router.add_api_route(path, endpoint, methods=["POST"], route_class_override=AudioResourceRoute)


def _minutes_bytes(req: Any) -> int:
    """Return the exact WAV size of a render lasting ``req.duration_minutes``."""
    return audio.wav_bytes(audio.frames_for_minutes(req.duration_minutes, _rate()))


def _render(kind: str, params: dict[str, Any], sample_rate: int) -> PcmWavStream:
    """Render one clinical type from its validated parameters."""
    minutes = params.get("duration_minutes", 0.0)
    if kind == "pain_management":
        return audio.render_pain_management(
            duration_minutes=minutes,
            pain_type=PainType(params["pain_type"]),
            intensity=params["intensity"],
            sample_rate=sample_rate,
        )
    if kind == "endorphin_release":
        return audio.render_endorphin_release(duration_minutes=minutes, sample_rate=sample_rate)
    if kind == "psychedelic_session":
        return audio.render_psychedelic_session(
            substance=PsychedelicSubstance(params["substance"]),
            duration_hours=params["duration_hours"],
            delivery=params["delivery"],
            sample_rate=sample_rate,
        )
    if kind == "psychedelic_integration":
        return audio.render_psychedelic_integration(
            duration_minutes=minutes, delivery=params["delivery"], sample_rate=sample_rate
        )
    if kind == "craving_reduction":
        return audio.render_craving_reduction(
            duration_minutes=minutes,
            addiction_type=AddictionType(params["addiction_type"]),
            sample_rate=sample_rate,
        )
    if kind == "neuroplasticity":
        return audio.render_neuroplasticity(duration_minutes=minutes, sample_rate=sample_rate)
    if kind == "vagal_toning":
        return audio.render_vagal_toning(
            duration_minutes=minutes, intensity=params["intensity"], sample_rate=sample_rate
        )
    if kind == "grounding":
        return audio.render_grounding(
            duration_minutes=minutes, delivery=params["delivery"], sample_rate=sample_rate
        )
    if kind == "sensory_regulation":
        return audio.render_sensory_regulation(
            state=params["state"], duration_minutes=minutes, sample_rate=sample_rate
        )
    if kind == "social_anxiety_support":
        return audio.render_social_anxiety_support(
            duration_minutes=minutes, sample_rate=sample_rate
        )
    if kind == "gait_entrainment":
        cadence = params.get("cadence") or params["target_cadence"]
        return audio.render_gait_entrainment(
            duration_minutes=minutes,
            cadence=cadence,
            cue_type=params["cue_type"],
            sample_rate=sample_rate,
        )
    return audio.render_adaptive_gait(
        duration_minutes=minutes,
        starting_cadence=params["starting_cadence"],
        target_cadence=params["target_cadence"],
        sample_rate=sample_rate,
    )


@router.get("/status")
def clinical_expansion_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Report the service status and its clinical catalogue."""
    return {"available": True, "status": _service().get_status()}


@estimated_output_bytes(_minutes_bytes)
def generate_pain_management(
    req: PainManagementRequest,
    user_id: str = Depends(get_current_user_id),
) -> RenderedStreamResponse:
    """Stream a gate-control pain management WAV."""
    stream = _render("pain_management", req.model_dump(), _rate())
    return _wav_response(stream, f"pain_{req.pain_type}_{req.duration_minutes}min.wav")


_queued("/pain-management", generate_pain_management)


@estimated_output_bytes(_minutes_bytes)
def generate_endorphin_release(
    req: EndorphinReleaseRequest = Query(),
    user_id: str = Depends(get_current_user_id),
) -> RenderedStreamResponse:
    """Stream an endorphin-release WAV."""
    stream = _render("endorphin_release", req.model_dump(), _rate())
    return _wav_response(stream, f"endorphin_release_{req.duration_minutes}min.wav")


_queued("/endorphin-release", generate_endorphin_release)


def _psychedelic_bytes(req: PsychedelicSessionRequest) -> int:
    """Return the exact WAV size of a psychedelic session."""
    return audio.wav_bytes(audio.frames_for_hours(req.duration_hours, _rate()))


@estimated_output_bytes(_psychedelic_bytes)
def generate_psychedelic_session(
    req: PsychedelicSessionRequest,
    user_id: str = Depends(get_current_user_id),
) -> RenderedStreamResponse:
    """Stream a phased psychedelic session WAV."""
    stream = _render("psychedelic_session", req.model_dump(), _rate())
    return _wav_response(stream, f"psychedelic_{req.substance}_{req.duration_hours}h.wav")


_queued("/psychedelic-session", generate_psychedelic_session)


@estimated_output_bytes(_minutes_bytes)
def generate_psychedelic_integration(
    req: PsychedelicIntegrationRequest = Query(),
    user_id: str = Depends(get_current_user_id),
) -> RenderedStreamResponse:
    """Stream a psychedelic integration WAV."""
    stream = _render("psychedelic_integration", req.model_dump(), _rate())
    return _wav_response(stream, f"integration_{req.duration_minutes}min.wav")


_queued("/psychedelic-integration", generate_psychedelic_integration)


@estimated_output_bytes(_minutes_bytes)
def generate_addiction_support(
    req: AddictionSupportRequest,
    user_id: str = Depends(get_current_user_id),
) -> RenderedStreamResponse:
    """Stream a craving-reduction or neuroplasticity WAV."""
    stream = _render(req.protocol, req.model_dump(), _rate())
    return _wav_response(stream, f"addiction_{req.protocol}_{req.duration_minutes}min.wav")


_queued("/addiction-support", generate_addiction_support)


@estimated_output_bytes(_minutes_bytes)
def generate_ptsd_support(
    req: PTSDSupportRequest,
    user_id: str = Depends(get_current_user_id),
) -> RenderedStreamResponse:
    """Stream a vagal-toning WAV, or grounding for the grounding and bilateral protocols."""
    kind = "vagal_toning" if req.protocol == "vagal_toning" else "grounding"
    stream = _render(kind, req.model_dump(), _rate())
    return _wav_response(stream, f"ptsd_{req.protocol}_{req.duration_minutes}min.wav")


_queued("/ptsd-support", generate_ptsd_support)


@estimated_output_bytes(_minutes_bytes)
def generate_autism_sensory_support(
    req: SensoryRegulationRequest = Query(),
    user_id: str = Depends(get_current_user_id),
) -> RenderedStreamResponse:
    """Stream a sensory-regulation WAV."""
    stream = _render("sensory_regulation", req.model_dump(), _rate())
    return _wav_response(stream, f"sensory_{req.state}_{req.duration_minutes}min.wav")


_queued("/autism-sensory", generate_autism_sensory_support)


@estimated_output_bytes(_minutes_bytes)
def generate_parkinson_gait(
    req: GaitEntrainmentRequest,
    user_id: str = Depends(get_current_user_id),
) -> RenderedStreamResponse:
    """Stream a steady or adaptive gait-entrainment WAV."""
    kind = "adaptive_gait" if req.adaptive else "gait_entrainment"
    stream = _render(kind, req.model_dump(), _rate())
    return _wav_response(stream, f"gait_{req.target_cadence}bpm_{req.duration_minutes}min.wav")


_queued("/parkinson-gait", generate_parkinson_gait)


def _session_bytes(req: ClinicalSessionRequest) -> int:
    """Return the exact WAV size of a clinical session."""
    if req.clinical_type == "psychedelic_session":
        frames = audio.frames_for_hours(req.params["duration_hours"], _rate())
    else:
        frames = audio.frames_for_minutes(req.params["duration_minutes"], _rate())
    return audio.wav_bytes(frames)


@estimated_output_bytes(_session_bytes)
def generate_clinical_session(
    req: ClinicalSessionRequest,
    user_id: str = Depends(get_current_user_id),
) -> RenderedStreamResponse:
    """Stream a clinical session WAV of the requested type."""
    stream = _render(req.clinical_type, req.params, _rate())
    return _wav_response(stream, f"{req.clinical_type}.wav")


_queued("/session", generate_clinical_session)
