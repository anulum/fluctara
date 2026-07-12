# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Expansion Compatibility
"""Standalone-compatible Phase 40 clinical expansion routes."""

from __future__ import annotations

from io import BytesIO
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.expansion.clinical_expansion_compat import (
    ClinicalExpansionCompatService,
    get_clinical_expansion_compat_service,
)

router = APIRouter(prefix="/api/v3/clinical-expansion", tags=["clinical-expansion"])


class PainManagementRequest(BaseModel):
    duration_minutes: float = Field(30, ge=10, le=60)
    pain_type: str = Field(
        "chronic_general",
        pattern="^(chronic_general|neuropathic|inflammatory|fibromyalgia|migraine|acute|phantom|cancer)$",
    )
    intensity: float = Field(5, ge=1, le=10)
    location: str = "general"


class PsychedelicSessionRequest(BaseModel):
    substance: str = Field(
        "psilocybin",
        pattern="^(psilocybin|mdma|lsd|ketamine|ayahuasca|dmt)$",
    )
    dose_level: str = Field("moderate", pattern="^(micro|low|moderate|high|heroic)$")
    duration_hours: float = Field(5, ge=1, le=12)
    setting: str = Field("clinic", pattern="^(clinic|retreat|home)$")


class AddictionSupportRequest(BaseModel):
    duration_minutes: float = Field(15, ge=5, le=30)
    addiction_type: str = Field(
        "alcohol",
        pattern="^(alcohol|opioids|stimulants|nicotine|cannabis|behavioral)$",
    )
    protocol: str = Field("craving_reduction", pattern="^(craving_reduction|neuroplasticity)$")


class PTSDSupportRequest(BaseModel):
    duration_minutes: float = Field(30, ge=10, le=60)
    protocol: str = Field("vagal_toning", pattern="^(vagal_toning|grounding|bilateral)$")
    intensity: str = Field("gentle", pattern="^(gentle|moderate)$")


class GaitEntrainmentRequest(BaseModel):
    duration_minutes: float = Field(20, ge=5, le=45)
    target_cadence: int = Field(100, ge=40, le=150)
    cue_type: str = Field("metronome", pattern="^(metronome|drum|tone)$")
    adaptive: bool = False
    starting_cadence: int = Field(80, ge=40, le=120)


class ClinicalSessionRequest(BaseModel):
    clinical_type: str
    params: dict[str, Any] = Field(default_factory=dict)


def _service() -> ClinicalExpansionCompatService:
    return get_clinical_expansion_compat_service()


def _wav_response(wav_bytes: bytes, filename: str) -> StreamingResponse:
    return StreamingResponse(
        BytesIO(wav_bytes),
        media_type="audio/wav",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


def _bad_request(exc: Exception) -> HTTPException:
    return HTTPException(status_code=400, detail=str(exc))


@router.get("/status")
def clinical_expansion_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    return {"available": True, "status": _service().get_status()}


@router.post("/pain-management")
def generate_pain_management(
    request: PainManagementRequest,
    user_id: str = Depends(get_current_user_id),
) -> StreamingResponse:
    try:
        wav_bytes = _service().generate_pain_management_wav(
            request.duration_minutes,
            request.pain_type,
            request.intensity,
            request.location,
        )
    except ValueError as exc:
        raise _bad_request(exc) from exc
    filename = f"pain_{request.pain_type}_{request.duration_minutes}min.wav"
    return _wav_response(wav_bytes, filename)


@router.post("/endorphin-release")
def generate_endorphin_release(
    duration_minutes: float = Query(20, ge=10, le=45),
    user_id: str = Depends(get_current_user_id),
) -> StreamingResponse:
    wav_bytes = _service().generate_endorphin_release_wav(duration_minutes)
    filename = f"endorphin_release_{duration_minutes}min.wav"
    return _wav_response(wav_bytes, filename)


@router.post("/psychedelic-session")
def generate_psychedelic_session(
    request: PsychedelicSessionRequest,
    user_id: str = Depends(get_current_user_id),
) -> StreamingResponse:
    try:
        wav_bytes = _service().generate_psychedelic_session_wav(
            request.substance,
            request.dose_level,
            request.duration_hours,
            request.setting,
        )
    except ValueError as exc:
        raise _bad_request(exc) from exc
    filename = f"psychedelic_{request.substance}_{request.duration_hours}h.wav"
    return _wav_response(wav_bytes, filename)


@router.post("/psychedelic-integration")
def generate_psychedelic_integration(
    duration_minutes: float = Query(30, ge=15, le=60),
    user_id: str = Depends(get_current_user_id),
) -> StreamingResponse:
    wav_bytes = _service().generate_psychedelic_integration_wav(duration_minutes)
    filename = f"integration_{duration_minutes}min.wav"
    return _wav_response(wav_bytes, filename)


@router.post("/addiction-support")
def generate_addiction_support(
    request: AddictionSupportRequest,
    user_id: str = Depends(get_current_user_id),
) -> StreamingResponse:
    try:
        wav_bytes = _service().generate_addiction_support_wav(
            request.duration_minutes,
            request.addiction_type,
            request.protocol,
        )
    except ValueError as exc:
        raise _bad_request(exc) from exc
    filename = f"addiction_{request.protocol}_{request.duration_minutes}min.wav"
    return _wav_response(wav_bytes, filename)


@router.post("/ptsd-support")
def generate_ptsd_support(
    request: PTSDSupportRequest,
    user_id: str = Depends(get_current_user_id),
) -> StreamingResponse:
    protocol = "grounding" if request.protocol != "vagal_toning" else request.protocol
    wav_bytes = _service().generate_ptsd_support_wav(
        request.duration_minutes,
        protocol,
        request.intensity,
    )
    filename = f"ptsd_{request.protocol}_{request.duration_minutes}min.wav"
    return _wav_response(wav_bytes, filename)


@router.post("/autism-sensory")
def generate_autism_sensory_support(
    state: str = Query("overstimulated"),
    duration_minutes: float = Query(15, ge=5, le=30),
    user_id: str = Depends(get_current_user_id),
) -> StreamingResponse:
    wav_bytes = _service().generate_autism_sensory_wav(state, duration_minutes)
    filename = f"sensory_{state}_{duration_minutes}min.wav"
    return _wav_response(wav_bytes, filename)


@router.post("/parkinson-gait")
def generate_parkinson_gait(
    request: GaitEntrainmentRequest,
    user_id: str = Depends(get_current_user_id),
) -> StreamingResponse:
    wav_bytes = _service().generate_parkinson_gait_wav(
        request.duration_minutes,
        request.target_cadence,
        request.cue_type,
        request.adaptive,
        request.starting_cadence,
    )
    filename = f"gait_{request.target_cadence}bpm_{request.duration_minutes}min.wav"
    return _wav_response(wav_bytes, filename)


@router.post("/session")
def generate_clinical_session(
    request: ClinicalSessionRequest,
    user_id: str = Depends(get_current_user_id),
) -> StreamingResponse:
    try:
        wav_bytes = _service().generate_clinical_session_wav(
            request.clinical_type,
            request.params,
        )
    except (ValueError, TypeError) as exc:
        # params is free-form; a null/non-numeric value fed to a float()/int()
        # coercion in the service (e.g. duration_minutes, intensity) raises
        # TypeError/ValueError — a client error, not a 500.
        raise _bad_request(exc) from exc
    return _wav_response(wav_bytes, f"{request.clinical_type}.wav")
