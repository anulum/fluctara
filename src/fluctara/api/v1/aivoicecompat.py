# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — AI Voice Compatibility
"""Standalone-compatible Phase 37 AI voice routes.

``POST /generative-soundscape`` is a queued audio generator: it requires an
``Idempotency-Key``, reserves one ``audio_generations`` unit through the durable render
queue and answers like ``/api/v1/audio`` generators (200 with the WAV, 202 while
rendering, 429 at capacity). The worker renders and seals the WAV block by block
(:mod:`fluctara.voiceai.soundscape_audio`). The other routes are plain JSON.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.audio_accounting import AudioResourceRoute
from fluctara.api.v1.audio_render_queue import RenderedStreamResponse, estimated_output_bytes
from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import (
    get_rights_store,
    require_biometric_choice,
    require_processing_allowed,
)
from fluctara.privacy.registry import ProcessingAction
from fluctara.voiceai.compat import AIVoiceCompatService, get_ai_voice_compat_service
from fluctara.voiceai.soundscape_audio import (
    SoundscapeMood,
    SoundscapeStyle,
    render_soundscape,
    soundscape_wav_bytes,
)
from fluctara.voiceai.twin_retention import twin_lock

router = APIRouter(prefix="/api/v3/ai-voice", tags=["ai-voice"])


class GenerativeSoundscapeRequest(BaseModel):
    """Parameters of a generative soundscape render."""

    model_config = ConfigDict(allow_inf_nan=False)
    duration_minutes: float = Field(10, ge=5, le=60)
    style: str = Field(
        "ambient",
        pattern="^(ambient|nature|cosmic|minimal|drone|generative)$",
    )
    mood: str = Field("calm", pattern="^(calm|focus|energize|meditative|dreamy)$")
    evolution_rate: float = Field(0.5, ge=0.1, le=1.0)


def _service() -> AIVoiceCompatService:
    """Return the process-wide AI voice service."""
    return get_ai_voice_compat_service()


@router.get("/status")
def ai_voice_status() -> dict[str, Any]:
    """Report the service status and its features."""
    return {"available": True, "status": _service().get_status()}


@router.post("/analyze-voice")
def analyze_voice_biomarkers(
    audio_data: bytes = Body(...),
    analysis_type: str = Query(
        "mood",
        pattern="^(mood|stress|fatigue|depression_indicators|anxiety_indicators)$",
    ),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Analyse a raw float32 or 16-bit PCM recording after biometric-choice consent."""
    require_biometric_choice(user_id)
    return _service().analyze_voice(audio_data, analysis_type)


def _soundscape_wav_bytes(req: GenerativeSoundscapeRequest) -> int:
    """Return the exact WAV size of a soundscape render."""
    return soundscape_wav_bytes(req.duration_minutes)


@estimated_output_bytes(_soundscape_wav_bytes)
def generate_ai_soundscape(req: GenerativeSoundscapeRequest) -> RenderedStreamResponse:
    """Stream the generative soundscape of the requested style and mood."""
    stream = render_soundscape(
        duration_minutes=req.duration_minutes,
        style=SoundscapeStyle(req.style),
        mood=SoundscapeMood(req.mood),
        evolution_rate=req.evolution_rate,
    )
    filename = f"generative_{req.style}_{req.mood}_{req.duration_minutes}min.wav"
    return RenderedStreamResponse(
        stream.iter_bytes(),
        media_type="audio/wav",
        content_length=stream.content_length,
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


router.add_api_route(
    "/generative-soundscape",
    generate_ai_soundscape,
    methods=["POST"],
    route_class_override=AudioResourceRoute,
)


@router.post("/digital-twin/create")
def create_digital_twin(
    user_profile: dict[str, Any] = Body(...),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, str]:
    """Create a private twin with biometric consent. Withdrawal deletes its profile."""
    with twin_lock(user_id):
        require_biometric_choice(user_id)
        twin_id = _service().create_twin(user_profile, owner=user_id)
    return {"twin_id": twin_id, "status": "created"}


@router.post("/digital-twin/{twin_id}/recommend")
def get_twin_recommendation(
    twin_id: str,
    context: dict[str, Any] = Body(...),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Check consent before collecting context and using or creating the caller's twin."""
    with twin_lock(user_id):
        require_biometric_choice(user_id)
        require_processing_allowed(
            user_id, "PUR-BIOMETRIC", ProcessingAction.USE, get_rights_store()
        )
        return _service().recommend(twin_id, context, owner=user_id)
