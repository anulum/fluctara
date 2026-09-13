# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Protocols Compatibility
"""Standalone-compatible Phase 36 clinical protocols routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.audio.pcm_stream import PcmWavStream
from fluctara.protocols.clinical_protocols_compat import (
    ClinicalProtocolsCompatService,
    get_clinical_protocols_compat_service,
)

router = APIRouter(prefix="/api/v3/clinical-protocols", tags=["clinical-protocols"])


class GammaProtocolRequest(BaseModel):
    """Parameters of a gamma-stimulation render."""

    duration_minutes: float = Field(20, ge=5, le=60)
    frequency: float = Field(40.0, ge=30, le=50)
    modulation_type: str = Field("continuous", pattern="^(continuous|pulsed|alternating)$")
    include_visual_cue: bool = False


class VagusStimulationRequest(BaseModel):
    """Parameters of a vagal-stimulation render."""

    duration_minutes: float = Field(15, ge=5, le=45)
    protocol: str = Field(
        "anti_stress",
        pattern="^(anti_stress|anti_inflammatory|digestive|sleep_prep)$",
    )
    intensity: str = Field("moderate", pattern="^(gentle|moderate|strong)$")


class HRVCoherenceRequest(BaseModel):
    """Parameters of an HRV-coherence breathing-guide render."""

    duration_minutes: float = Field(10, ge=5, le=30)
    breathing_rate: float = Field(6.0, ge=4, le=10)
    target_coherence: float = Field(0.8, ge=0.5, le=1.0)


class TinnitusProtocolRequest(BaseModel):
    """Parameters of a tinnitus-management render."""

    duration_minutes: float = Field(20, ge=10, le=60)
    tinnitus_frequency: float = Field(6000, ge=1000, le=15000)
    protocol_type: str = Field(
        "notched",
        pattern="^(notched|masking|residual_inhibition|neuromodulation)$",
    )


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


def _wav_response(stream: PcmWavStream, filename: str) -> StreamingResponse:
    """Stream a measured WAV block by block with its exact length declared."""
    return StreamingResponse(
        stream.iter_bytes(),
        media_type="audio/wav",
        headers={
            "Content-Disposition": f"attachment; filename={filename}",
            "Content-Length": str(stream.content_length),
        },
    )


def _bad_request(exc: Exception) -> HTTPException:
    """Turn a validation error into a 400 response."""
    return HTTPException(status_code=400, detail=str(exc))


@router.get("/status")
def clinical_protocols_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Report the service status and its protocols."""
    return {"available": True, "status": _service().get_status()}


@router.post("/gamma")
def generate_gamma_protocol(
    request: GammaProtocolRequest,
    user_id: str = Depends(get_current_user_id),
) -> StreamingResponse:
    """Stream a gamma-stimulation WAV."""
    stream = _service().generate_gamma_wav(
        duration_minutes=request.duration_minutes,
        frequency=request.frequency,
        modulation_type=request.modulation_type,
    )
    filename = f"gamma_{request.frequency}hz_{request.duration_minutes}min.wav"
    return _wav_response(stream, filename)


@router.post("/vagus")
def generate_vagus_stimulation(
    request: VagusStimulationRequest,
    user_id: str = Depends(get_current_user_id),
) -> StreamingResponse:
    """Stream a vagal-stimulation WAV."""
    stream = _service().generate_vagus_wav(
        duration_minutes=request.duration_minutes,
        protocol=request.protocol,
        intensity=request.intensity,
    )
    filename = f"vagus_{request.protocol}_{request.duration_minutes}min.wav"
    return _wav_response(stream, filename)


@router.post("/hrv-coherence")
def generate_hrv_coherence(
    request: HRVCoherenceRequest,
    user_id: str = Depends(get_current_user_id),
) -> StreamingResponse:
    """Stream an HRV-coherence breathing-guide WAV."""
    stream = _service().generate_hrv_wav(
        duration_minutes=request.duration_minutes,
        breathing_rate=request.breathing_rate,
        target_coherence=request.target_coherence,
    )
    filename = f"hrv_coherence_{request.breathing_rate}bpm_{request.duration_minutes}min.wav"
    return _wav_response(stream, filename)


@router.post("/tinnitus")
def generate_tinnitus_protocol(
    request: TinnitusProtocolRequest,
    user_id: str = Depends(get_current_user_id),
) -> StreamingResponse:
    """Stream a tinnitus-management WAV."""
    stream = _service().generate_tinnitus_wav(
        duration_minutes=request.duration_minutes,
        tinnitus_frequency=request.tinnitus_frequency,
        protocol_type=request.protocol_type,
    )
    filename = f"tinnitus_{request.protocol_type}_{request.duration_minutes}min.wav"
    return _wav_response(stream, filename)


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
