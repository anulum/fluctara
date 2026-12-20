# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Voiceai
"""REST endpoints for voice biomarkers, generative soundscapes, digital twin.

Persistence
-----------
Voice biomarker history and the digital twin are ORM-backed (``GenericStore``,
engine ``"voiceai"``): every route resolves a request-scoped ``VoiceAI`` suite
behind ``Depends(get_db)``, so per-user records survive restarts. The suite
import (numpy + acoustics) stays deferred to the first request via a lazy
import inside the dependency, so importing this route module is cheap. The
former module-global in-memory suite is gone.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from fluctara.api.v1.deps import ListLimit, get_current_user_id
from fluctara.api.v1.privacy import (
    get_rights_store,
    require_biometric_choice,
    require_processing_allowed,
)
from fluctara.db.deps import get_db
from fluctara.privacy.registry import ProcessingAction
from fluctara.voiceai.twin_retention import twin_lock

if TYPE_CHECKING:
    from fluctara.voiceai.suite import VoiceAI

router = APIRouter(prefix="/api/v1/voiceai", tags=["voiceai"])


def _suite(db: Session = Depends(get_db)) -> VoiceAI:
    """Request-scoped ORM-backed voice suite (heavy import deferred to first call)."""
    from fluctara.voiceai.suite import VoiceAI

    return VoiceAI(db=db)


class AnalyzeRequest(BaseModel):
    """Optional audio samples for voice analysis."""

    model_config = ConfigDict(allow_inf_nan=False)
    audio_samples: list[float] | None = None


class SoundscapeRequest(BaseModel):
    """Soundscape selection and rendering parameters."""

    model_config = ConfigDict(allow_inf_nan=False)
    soundscape_type: str = "rain"
    intensity: float = Field(0.5, ge=0, le=1)
    variation: float = 0.3
    binaural_hz: float | None = None
    duration_minutes: int = 30


class TwinUpdateRequest(BaseModel):
    """Observations used to update the caller's digital twin."""

    model_config = ConfigDict(allow_inf_nan=False)
    stress: float | None = None
    energy: float | None = None
    focus: float | None = None
    sleep_quality: float | None = None
    coherence: float | None = None


@router.post("/voice/analyze")
def analyze_voice(
    req: AnalyzeRequest,
    user_id: str = Depends(get_current_user_id),
    suite: VoiceAI = Depends(_suite),
) -> Any:
    """Measure voice biomarkers from the caller's recording and keep them in their history.

    Pitch, jitter, shimmer and the stress and fatigue indicators are biometric, so the
    analysis needs the explicit ``PUR-BIOMETRIC`` choice (:func:`require_biometric_choice`).
    """
    require_biometric_choice(user_id)
    result = suite.analyze_voice(req.audio_samples, user_id)
    return asdict(result)


@router.get("/voice/history")
def voice_history(
    user_id: str = Depends(get_current_user_id),
    limit: ListLimit = 20,
    suite: VoiceAI = Depends(_suite),
) -> Any:
    """Return the caller's voice biomarker history, up to ``limit`` (1–200)."""
    return {"history": suite.get_biomarker_history(user_id, limit)}


@router.post("/soundscape/generate")
def generate_soundscape(req: SoundscapeRequest, suite: VoiceAI = Depends(_suite)) -> Any:
    """Render the requested soundscape through the voice service."""
    from fluctara.voiceai.suite import SoundscapeConfig

    cfg = SoundscapeConfig(
        soundscape_type=req.soundscape_type,
        intensity=req.intensity,
        variation=req.variation,
        binaural_hz=req.binaural_hz,
        duration_minutes=req.duration_minutes,
    )
    return suite.generate_soundscape(cfg)


@router.get("/soundscape/types")
def soundscape_types(suite: VoiceAI = Depends(_suite)) -> Any:
    """List the soundscape types supported by the current service."""
    return {"types": suite.get_soundscape_types()}


def _update_twin_state(suite: VoiceAI, user_id: str, req: TwinUpdateRequest) -> dict[str, Any]:
    twin = suite.update_twin(
        user_id, req.stress, req.energy, req.focus, req.sleep_quality, req.coherence
    )
    return asdict(twin)


@router.post("/twin")
def update_twin(
    req: TwinUpdateRequest,
    user_id: str = Depends(get_current_user_id),
    suite: VoiceAI = Depends(_suite),
) -> Any:
    """Store self-reported levels with explicit biometric consent until withdrawal."""
    with twin_lock(user_id):
        require_biometric_choice(user_id)
        return _update_twin_state(suite, user_id, req)


@router.post("/twin/{path_user_id}")
def update_twin_for_user(
    path_user_id: str,
    req: TwinUpdateRequest,
    user_id: str = Depends(get_current_user_id),
    suite: VoiceAI = Depends(_suite),
) -> Any:
    """Update the consenting caller's twin regardless of the legacy path label."""
    del path_user_id
    with twin_lock(user_id):
        require_biometric_choice(user_id)
        return _update_twin_state(suite, user_id, req)


@router.get("/twin")
def get_twin(
    user_id: str = Depends(get_current_user_id),
    suite: VoiceAI = Depends(_suite),
) -> Any:
    """Return the caller's current twin or null with active biometric consent."""
    with twin_lock(user_id):
        require_processing_allowed(
            user_id, "PUR-BIOMETRIC", ProcessingAction.USE, get_rights_store()
        )
        return suite.get_twin(user_id)


@router.get("/twin/{path_user_id}")
def get_twin_for_user(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    suite: VoiceAI = Depends(_suite),
) -> Any:
    """Read the consenting caller's twin regardless of the legacy path label."""
    del path_user_id
    with twin_lock(user_id):
        require_processing_allowed(
            user_id, "PUR-BIOMETRIC", ProcessingAction.USE, get_rights_store()
        )
        return suite.get_twin(user_id)
