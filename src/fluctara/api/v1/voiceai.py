# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Voiceai
"""REST endpoints for voice biomarkers, generative soundscapes, digital twin."""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db

if TYPE_CHECKING:
    from fluctara.voiceai.engine import VoiceAIEngine
    from fluctara.voiceai.orm_engine import ORMVoiceAIEngine

router = APIRouter(prefix="/api/v1/voiceai", tags=["voiceai"])


_inmem: VoiceAIEngine | None = None


def _get_inmem() -> VoiceAIEngine:
    global _inmem
    if _inmem is None:
        from fluctara.voiceai.engine import VoiceAIEngine

        _inmem = VoiceAIEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMVoiceAIEngine:
    from fluctara.voiceai.orm_engine import ORMVoiceAIEngine

    return ORMVoiceAIEngine(db=db)


class AnalyzeRequest(BaseModel):
    audio_samples: list[float] | None = None


class SoundscapeRequest(BaseModel):
    soundscape_type: str = "rain"
    intensity: float = Field(0.5, ge=0, le=1)
    variation: float = 0.3
    binaural_hz: float | None = None
    duration_minutes: int = 30


class TwinUpdateRequest(BaseModel):
    stress: float | None = None
    energy: float | None = None
    focus: float | None = None
    sleep_quality: float | None = None
    coherence: float | None = None


@router.post("/voice/analyze")
def analyze_voice(
    req: AnalyzeRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    result = _get_inmem().analyze_voice(req.audio_samples, user_id)
    return asdict(result)


@router.get("/voice/history")
def voice_history(user_id: str = Depends(get_current_user_id), limit: int = 20) -> Any:
    return {"history": _get_inmem().get_biomarker_history(user_id, limit)}


@router.post("/soundscape/generate")
def generate_soundscape(req: SoundscapeRequest) -> Any:
    from fluctara.voiceai.engine import SoundscapeConfig

    cfg = SoundscapeConfig(
        soundscape_type=req.soundscape_type,
        intensity=req.intensity,
        variation=req.variation,
        binaural_hz=req.binaural_hz,
        duration_minutes=req.duration_minutes,
    )
    return _get_inmem().generate_soundscape(cfg)


@router.get("/soundscape/types")
def soundscape_types() -> Any:
    return {"types": _get_inmem().get_soundscape_types()}


def _update_twin_state(user_id: str, req: TwinUpdateRequest) -> dict[str, Any]:
    twin = _get_inmem().update_twin(
        user_id, req.stress, req.energy, req.focus, req.sleep_quality, req.coherence
    )
    return asdict(twin)


def _get_twin_state(user_id: str) -> Any:
    return _get_inmem().get_twin(user_id)


@router.post("/twin")
def update_twin(req: TwinUpdateRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    return _update_twin_state(user_id, req)


@router.post("/twin/{path_user_id}")
def update_twin_for_user(
    path_user_id: str,
    req: TwinUpdateRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    # The path segment is ignored; a caller only ever updates their own twin.
    del path_user_id
    return _update_twin_state(user_id, req)


@router.get("/twin")
def get_twin(user_id: str = Depends(get_current_user_id)) -> Any:
    return _get_twin_state(user_id)


@router.get("/twin/{path_user_id}")
def get_twin_for_user(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    # The path segment is ignored; a caller only ever reads their own twin.
    del path_user_id
    return _get_twin_state(user_id)
