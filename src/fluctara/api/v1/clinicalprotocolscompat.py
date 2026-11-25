# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Protocols Compatibility
"""Standalone-compatible Phase 36 clinical protocols routes.

The four audio routes are queued generators: they require an ``Idempotency-Key``, reserve
one ``audio_generations`` unit through the durable render queue and answer like
``/api/v1/audio`` generators (200 with the WAV, 202 while rendering, 429 at capacity).
The worker seals each WAV block by block. The catalogue and GENUS routes are plain JSON.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, model_validator

from fluctara.api.v1.audio_accounting import AudioResourceRoute
from fluctara.api.v1.audio_render_queue import RenderedStreamResponse, estimated_output_bytes
from fluctara.api.v1.deps import get_current_user_id
from fluctara.audio.pcm_stream import PcmWavStream
from fluctara.audio.rhythm_delivery import CARRIER_MAX_HZ, CARRIER_MIN_HZ
from fluctara.protocols.clinical_protocol_audio import frame_count
from fluctara.protocols.clinical_protocols_compat import (
    ClinicalProtocolsCompatService,
    get_clinical_protocols_compat_service,
)
from fluctara.protocols.tinnitus_modes import NEUROMODULATION_REFUSAL, WITHDRAWN_TINNITUS_MODE

router = APIRouter(prefix="/api/v3/clinical-protocols", tags=["clinical-protocols"])


class _TimedRender(BaseModel):
    """Common shape of a render request: every render has a duration in minutes."""

    duration_minutes: float


class GammaProtocolRequest(_TimedRender):
    """Parameters of a gamma-stimulation render."""

    duration_minutes: float = Field(20, ge=5, le=60)
    frequency: float = Field(40.0, ge=30, le=50)
    modulation_type: str = Field("continuous", pattern="^(continuous|pulsed|alternating)$")
    include_visual_cue: bool = False


class VagusStimulationRequest(_TimedRender):
    """Parameters of a vagal-stimulation render."""

    duration_minutes: float = Field(15, ge=5, le=45)
    protocol: str = Field(
        "anti_stress",
        pattern="^(anti_stress|anti_inflammatory|digestive|sleep_prep)$",
    )
    intensity: str = Field("moderate", pattern="^(gentle|moderate|strong)$")
    carrier_hz: int | None = Field(
        None,
        ge=CARRIER_MIN_HZ,
        le=CARRIER_MAX_HZ,
        description="Carrier in whole hertz; omitted, each protocol keeps its own carrier.",
    )
    delivery: str = Field(
        "amplitude_modulation",
        pattern="^(amplitude_modulation|binaural)$",
        description="Rhythm as loudness modulation (mono) or as the L/R difference (stereo).",
    )


class HRVCoherenceRequest(_TimedRender):
    """Parameters of an HRV-coherence breathing-guide render."""

    duration_minutes: float = Field(10, ge=5, le=30)
    breathing_rate: float = Field(6.0, ge=4, le=10)
    target_coherence: float = Field(0.8, ge=0.5, le=1.0)


class TinnitusProtocolRequest(_TimedRender):
    """Parameters of a tinnitus-management render."""

    duration_minutes: float = Field(20, ge=10, le=60)
    tinnitus_frequency: float = Field(6000, ge=1000, le=15000)
    protocol_type: str = Field(
        "notched",
        pattern="^(notched|masking|residual_inhibition|neuromodulation)$",
    )

    @model_validator(mode="after")
    def _offered(self) -> TinnitusProtocolRequest:
        """Refuse the withdrawn neuromodulation mode with its reason."""
        if self.protocol_type == WITHDRAWN_TINNITUS_MODE:
            raise ValueError(NEUROMODULATION_REFUSAL)
        return self


class GENUSPreventionRequest(BaseModel):
    """Age and conditions checked for the GENUS prevention protocol."""

    user_age: int = Field(55, ge=18, le=120)
    conditions: list[str] = Field(default_factory=list)


class GENUSSessionRecordRequest(BaseModel):
    """One GENUS session to add to the caller's history."""

    session_id: str
    duration_minutes: float = Field(60, ge=5, le=120)
    completed: bool = True
    modality: str = Field("audiovisual", pattern="^(audiovisual|audio_only|visual_only)$")
    date: str | None = None


def _service() -> ClinicalProtocolsCompatService:
    """Return the process-wide clinical protocols service."""
    return get_clinical_protocols_compat_service()


def _wav_response(stream: PcmWavStream, filename: str) -> RenderedStreamResponse:
    """Return a measured WAV that a render worker seals block by block."""
    return RenderedStreamResponse(
        stream.iter_bytes(),
        media_type="audio/wav",
        content_length=stream.content_length,
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


def _wav_bytes(req: _TimedRender) -> int:
    """Return the exact WAV size of the requested render at the service sample rate."""
    return 44 + frame_count(req.duration_minutes, _service().sample_rate) * 4


def _queued(path: str, endpoint: Callable[..., RenderedStreamResponse]) -> None:
    """Register ``endpoint`` as a queued, accounted POST generator at ``path``."""
    router.add_api_route(path, endpoint, methods=["POST"], route_class_override=AudioResourceRoute)


def _bad_request(exc: Exception) -> HTTPException:
    """Turn a validation error into a 400 response."""
    return HTTPException(status_code=400, detail=str(exc))


@router.get("/status")
def clinical_protocols_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Report the service status and its protocols."""
    return {"available": True, "status": _service().get_status()}


@estimated_output_bytes(_wav_bytes)
def generate_gamma_protocol(req: GammaProtocolRequest) -> RenderedStreamResponse:
    """Stream a gamma-stimulation WAV."""
    stream = _service().generate_gamma_wav(
        duration_minutes=req.duration_minutes,
        frequency=req.frequency,
        modulation_type=req.modulation_type,
    )
    filename = f"gamma_{req.frequency}hz_{req.duration_minutes}min.wav"
    return _wav_response(stream, filename)


_queued("/gamma", generate_gamma_protocol)


@estimated_output_bytes(_wav_bytes)
def generate_vagus_stimulation(req: VagusStimulationRequest) -> RenderedStreamResponse:
    """Stream a vagal-stimulation WAV."""
    stream = _service().generate_vagus_wav(
        duration_minutes=req.duration_minutes,
        protocol=req.protocol,
        intensity=req.intensity,
        carrier_hz=req.carrier_hz,
        delivery=req.delivery,
    )
    filename = f"vagus_{req.protocol}_{req.duration_minutes}min.wav"
    return _wav_response(stream, filename)


_queued("/vagus", generate_vagus_stimulation)


@estimated_output_bytes(_wav_bytes)
def generate_hrv_coherence(req: HRVCoherenceRequest) -> RenderedStreamResponse:
    """Stream an HRV-coherence breathing-guide WAV."""
    stream = _service().generate_hrv_wav(
        duration_minutes=req.duration_minutes,
        breathing_rate=req.breathing_rate,
        target_coherence=req.target_coherence,
    )
    filename = f"hrv_coherence_{req.breathing_rate}bpm_{req.duration_minutes}min.wav"
    return _wav_response(stream, filename)


_queued("/hrv-coherence", generate_hrv_coherence)


@estimated_output_bytes(_wav_bytes)
def generate_tinnitus_protocol(req: TinnitusProtocolRequest) -> RenderedStreamResponse:
    """Stream a tinnitus-management WAV."""
    stream = _service().generate_tinnitus_wav(
        duration_minutes=req.duration_minutes,
        tinnitus_frequency=req.tinnitus_frequency,
        protocol_type=req.protocol_type,
    )
    filename = f"tinnitus_{req.protocol_type}_{req.duration_minutes}min.wav"
    return _wav_response(stream, filename)


_queued("/tinnitus", generate_tinnitus_protocol)


@router.get("/genus/prevention/info")
def get_genus_prevention_info(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Describe the GENUS prevention protocol."""
    return _service().get_prevention_info()


@router.post("/genus/prevention/assess")
def assess_genus_prevention_eligibility(
    request: GENUSPreventionRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Assess eligibility for the GENUS prevention protocol."""
    return _service().assess_prevention_eligibility(request.user_age, request.conditions)


@router.post("/genus/prevention/start", response_model=None)
def start_genus_prevention_session(
    request: GENUSPreventionRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Start a prevention session, or refuse with the eligibility result."""
    eligibility = _service().assess_prevention_eligibility(request.user_age, request.conditions)
    if not eligibility["eligible"]:
        return JSONResponse(
            status_code=400,
            content={
                "error": "Not eligible for prevention protocol",
                "eligibility": eligibility,
            },
        )

    result = _service().start_prevention_session(request.user_age, request.conditions)
    return {
        **result,
        "protocol_type": "prevention",
        "target_demographic": "adults_55_plus",
    }


@router.get("/genus/consistency/{path_user_id}")
def get_genus_consistency(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the caller's GENUS sessions and metrics; the path account is ignored."""
    del path_user_id
    return _service().get_consistency(user_id)


@router.get("/genus/consistency/{path_user_id}/streak")
def get_genus_streak(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the caller's GENUS streak; the path account is ignored."""
    del path_user_id
    return _service().get_streak(user_id)


@router.post("/genus/record-session")
def record_genus_session(
    user_id: str = Depends(get_current_user_id),
    request: GENUSSessionRecordRequest = Body(...),
) -> dict[str, Any]:
    """Record a GENUS session for the caller."""
    try:
        return _service().record_genus_session(
            user_id=user_id,
            session_id=request.session_id,
            duration_minutes=request.duration_minutes,
            completed=request.completed,
            modality=request.modality,
            date_value=request.date,
        )
    except ValueError as exc:
        raise _bad_request(exc) from exc


@router.get("/genus/recommendations/{path_user_id}")
def get_genus_recommendations(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the caller's GENUS recommendations; the path account is ignored."""
    del path_user_id
    return _service().get_genus_recommendations(user_id)
