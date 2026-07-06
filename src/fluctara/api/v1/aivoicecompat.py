# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — AI Voice Compatibility
"""Standalone-compatible Phase 37 AI voice routes."""

from __future__ import annotations

from io import BytesIO
from typing import Any

from fastapi import APIRouter, Body, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.voiceai.compat import AIVoiceCompatService, get_ai_voice_compat_service

router = APIRouter(prefix="/api/v3/ai-voice", tags=["ai-voice"])


class GenerativeSoundscapeRequest(BaseModel):
    duration_minutes: float = Field(10, ge=5, le=60)
    style: str = Field(
        "ambient",
        pattern="^(ambient|nature|cosmic|minimal|drone|generative)$",
    )
    mood: str = Field("calm", pattern="^(calm|focus|energize|meditative|dreamy)$")
    evolution_rate: float = Field(0.5, ge=0.1, le=1.0)


def _service() -> AIVoiceCompatService:
    return get_ai_voice_compat_service()


def _wav_response(wav_bytes: bytes, filename: str) -> StreamingResponse:
    return StreamingResponse(
        BytesIO(wav_bytes),
        media_type="audio/wav",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.get("/status")
def ai_voice_status() -> dict[str, Any]:
    return {"available": True, "status": _service().get_status()}


@router.post("/analyze-voice")
def analyze_voice_biomarkers(
    audio_data: bytes = Body(...),
    analysis_type: str = Query(
        "mood",
        pattern="^(mood|stress|fatigue|depression_indicators|anxiety_indicators)$",
    ),
) -> dict[str, Any]:
    return _service().analyze_voice(audio_data, analysis_type)


@router.post("/generative-soundscape")
def generate_ai_soundscape(request: GenerativeSoundscapeRequest) -> StreamingResponse:
    wav_bytes = _service().generate_soundscape_wav(
        request.duration_minutes,
        request.style,
        request.mood,
        request.evolution_rate,
    )
    filename = f"generative_{request.style}_{request.mood}_{request.duration_minutes}min.wav"
    return _wav_response(wav_bytes, filename)


@router.post("/digital-twin/create")
def create_digital_twin(
    user_profile: dict[str, Any] = Body(...),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, str]:
    twin_id = _service().create_twin(user_profile, owner=user_id)
    return {"twin_id": twin_id, "status": "created"}


@router.post("/digital-twin/{twin_id}/recommend")
def get_twin_recommendation(
    twin_id: str,
    context: dict[str, Any] = Body(...),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    return _service().recommend(twin_id, context, owner=user_id)
