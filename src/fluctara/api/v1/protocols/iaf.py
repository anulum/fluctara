# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Individual alpha frequency routes
"""Individual alpha frequency: an estimate from age and traits, or detection from an EEG signal.

Detection reads a biometric recording, so it needs the explicit ``PUR-BIOMETRIC`` choice.
"""

from __future__ import annotations

from typing import Any

from fastapi import Depends
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
)

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.api.v1.protocols.routing import MAX_EEG_SAMPLE_RATE_HZ, StrictNumber, family_router

router = family_router()

#: Largest signal ``POST /iaf/from-eeg`` accepts (256 s at 256 Hz).
MAX_IAF_SAMPLES = 65536


class IAFEstimateRequest(BaseModel):
    """Inputs for age-and-trait IAF estimation (carries no biometric signal)."""

    model_config = ConfigDict(extra="forbid", strict=True)
    age: int = Field(ge=5, le=100)
    meditation_experience: bool = False
    cognitive_state: str = Field("resting", min_length=1, max_length=64)


class IAFFromEEGRequest(BaseModel):
    """Raw EEG signal (1–65 536 samples) and sample rate (0–100 000 Hz) for IAF detection."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    signal: list[StrictNumber] = Field(..., min_length=1, max_length=MAX_IAF_SAMPLES)
    sample_rate: StrictNumber = Field(256.0, gt=0.0, le=MAX_EEG_SAMPLE_RATE_HZ)


@router.post("/iaf/estimate", summary="Estimate individual alpha frequency")
def iaf_estimate(req: IAFEstimateRequest) -> Any:
    """Estimate a user's individual alpha frequency from inputs."""
    from dataclasses import asdict

    from fluctara.protocols.iaf import (
        CognitiveState,
        estimate_iaf,
        recommend,
    )

    traits = ["meditation_experienced"] if req.meditation_experience else None
    profile = estimate_iaf(req.age, traits)
    try:
        state = CognitiveState(req.cognitive_state)
        rec = asdict(recommend(profile, state))
    except ValueError:
        rec = None
    return {
        "iaf_hz": profile.iaf_hz,
        "bands": profile.bands,
        "recommendation": rec,
    }


@router.post("/iaf/from-eeg", summary="IAF from EEG")
def iaf_from_eeg(req: IAFFromEEGRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Estimate the individual alpha frequency from an EEG signal.

    The recording is biometric, so the estimate needs the explicit ``PUR-BIOMETRIC`` choice
    (:func:`require_biometric_choice`); nothing is kept.
    """
    require_biometric_choice(user_id)
    import numpy as np

    from fluctara.protocols.iaf import detect_iaf_from_eeg

    profile = detect_iaf_from_eeg(np.array(req.signal, dtype=float), float(req.sample_rate))
    return {
        "iaf_hz": profile.iaf_hz,
        "bands": profile.bands,
        "confidence": profile.confidence,
    }
