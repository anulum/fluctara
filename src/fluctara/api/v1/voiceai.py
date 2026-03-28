# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for voice biomarkers, generative soundscapes, digital twin."""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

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
    user_id: str = "default"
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
def analyze_voice(req: AnalyzeRequest) -> Any:
    result = _get_inmem().analyze_voice(req.audio_samples, req.user_id)
    return asdict(result)


@router.get("/voice/history/{user_id}")
def voice_history(user_id: str, limit: int = 20) -> Any:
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


@router.post("/twin/{user_id}")
def update_twin(user_id: str, req: TwinUpdateRequest) -> Any:
    twin = _get_inmem().update_twin(
        user_id, req.stress, req.energy, req.focus, req.sleep_quality, req.coherence
    )
    return asdict(twin)


@router.get("/twin/{user_id}")
def get_twin(user_id: str) -> Any:
    twin = _get_inmem().get_twin(user_id)
    if not twin:
        raise HTTPException(404, "No digital twin found")
    return twin
