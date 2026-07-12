# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Advanced Sleep Compatibility
"""Standalone-compatible Phase 39 advanced sleep routes."""

from __future__ import annotations

from io import BytesIO
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.sleep.advanced_sleep_compat import (
    AdvancedSleepCompatService,
    get_advanced_sleep_compat_service,
)

router = APIRouter(prefix="/api/v3/advanced-sleep", tags=["advanced-sleep"])


class SleepInductionRequest(BaseModel):
    duration_minutes: float = Field(30, ge=15, le=60)
    start_stage: str = Field("wake", pattern="^(wake|n1|n2)$")
    end_stage: str = Field("n2", pattern="^(n1|n2|n3)$")


class ChronotypeAssessmentRequest(BaseModel):
    meq_score: int = Field(50, ge=16, le=86)
    wake_time_preference: str | None = None
    sleep_time_preference: str | None = None


class SleepSessionRequest(BaseModel):
    session_type: str = Field(
        "sleep_induction",
        pattern="^(sleep_induction|rem_enhancement|wbtb|power_nap|core_sleep|reality_check)$",
    )
    duration_minutes: float = Field(30, ge=10, le=480)
    additional_params: dict[str, Any] = Field(default_factory=dict)


def _service() -> AdvancedSleepCompatService:
    return get_advanced_sleep_compat_service()


def _wav_response(wav_bytes: bytes, filename: str) -> StreamingResponse:
    return StreamingResponse(
        BytesIO(wav_bytes),
        media_type="audio/wav",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


def _bad_request(exc: Exception) -> HTTPException:
    return HTTPException(status_code=400, detail=str(exc))


@router.get("/status")
def advanced_sleep_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    return {"available": True, "status": _service().get_status()}


@router.post("/induction")
def generate_sleep_induction(
    request: SleepInductionRequest,
    user_id: str = Depends(get_current_user_id),
) -> StreamingResponse:
    wav_bytes = _service().generate_sleep_induction_wav(
        request.duration_minutes,
        request.start_stage,
        request.end_stage,
    )
    filename = f"sleep_induction_{request.duration_minutes}min.wav"
    return _wav_response(wav_bytes, filename)


@router.post("/chronotype/assess")
def assess_chronotype(
    request: ChronotypeAssessmentRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    return _service().assess_chronotype(request.meq_score)


@router.post("/chronotype/protocol")
def get_chronotype_protocol(
    chronotype: str = Query(...),
    goal: str = Query("sleep"),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    try:
        return _service().get_chronotype_protocol(chronotype, goal)
    except ValueError as exc:
        raise _bad_request(exc) from exc


@router.post("/dream/rem-enhancement")
def generate_rem_enhancement(
    duration_minutes: float = Query(60, ge=30, le=120),
    user_id: str = Depends(get_current_user_id),
) -> StreamingResponse:
    wav_bytes = _service().generate_rem_enhancement_wav(duration_minutes)
    filename = f"rem_enhancement_{duration_minutes}min.wav"
    return _wav_response(wav_bytes, filename)


@router.post("/dream/lucid")
def generate_lucid_dream_audio(
    wake_duration: int = Query(30, ge=15, le=60),
    return_duration: int = Query(60, ge=30, le=120),
    user_id: str = Depends(get_current_user_id),
) -> StreamingResponse:
    wav_bytes = _service().generate_wake_back_to_bed_wav(wake_duration, return_duration)
    filename = f"wbtb_lucid_{wake_duration}_{return_duration}min.wav"
    return _wav_response(wav_bytes, filename)


@router.post("/polyphasic/power-nap")
def generate_power_nap(
    duration_minutes: int = Query(20, ge=10, le=30),
    user_id: str = Depends(get_current_user_id),
) -> StreamingResponse:
    wav_bytes = _service().generate_power_nap_wav(duration_minutes)
    filename = f"power_nap_{duration_minutes}min.wav"
    return _wav_response(wav_bytes, filename)


@router.post("/session")
def generate_sleep_session(
    request: SleepSessionRequest,
    user_id: str = Depends(get_current_user_id),
) -> StreamingResponse:
    try:
        wav_bytes = _service().generate_sleep_session_wav(
            request.session_type,
            request.duration_minutes,
            **request.additional_params,
        )
    except (ValueError, TypeError) as exc:
        # additional_params is free-form; a non-numeric/null value fed to a
        # numeric coercion inside the service (e.g. wbtb wake_duration,
        # reality_check interval) raises TypeError/ValueError — a client error.
        raise _bad_request(exc) from exc
    filename = f"{request.session_type}_{request.duration_minutes}min.wav"
    return _wav_response(wav_bytes, filename)


@router.post("/debt/calculate")
def calculate_sleep_debt(
    sleep_history: list[dict[str, Any]] = Body(...),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    try:
        return _service().calculate_sleep_debt(sleep_history)
    except (ValueError, TypeError) as exc:
        # Each entry's hours/quality are coerced with float(); a non-numeric
        # string (ValueError) or null (TypeError) is a client error, not a 500.
        raise HTTPException(
            status_code=400,
            detail="Invalid sleep_history: 'hours' and 'quality' must be numeric",
        ) from exc
