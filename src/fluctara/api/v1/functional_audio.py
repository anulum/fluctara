# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Functional Carrier and Acoustic Dose API
"""Authenticated routes for claim-governed functional carriers and `LAeq` dose projection."""

from __future__ import annotations

import math
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from fluctara.api.v1.deps import get_current_user_id
from fluctara.audio.functional_carriers import (
    DEFAULT_CEILING_DBTP,
    DEFAULT_REFERENCE_SPL_DBA,
    DEFAULT_TARGET_LUFS,
    TUNING_PROFILES,
    VELVET_PINK_GOVERNANCE,
    AcousticDoseTracker,
    TuningName,
    VoicingName,
    functional_carrier_catalogue,
    generate_harmonic_triad,
    generate_velvet_pink_carrier,
    normalise_lufs_dbtp,
    project_acoustic_dose,
)
from fluctara.audio.synthesizer import stereo_to_wav_bytes

UserId = Annotated[str, Depends(get_current_user_id)]

router = APIRouter(
    prefix="/api/v1/audio/functional-carriers",
    tags=["audio"],
)


class FunctionalCarrierRenderRequest(BaseModel):
    """Bounded synthesis request for harmonic triads or narrowband velvet-pink carriers."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")

    mode: Literal["harmonic_triad", "velvet_pink"] = "harmonic_triad"
    tuning: TuningName = "standard_440"
    voicing: VoicingName = "major_just"
    root_hz: float | None = Field(default=None, ge=55.0, le=1_600.0)
    beat_hz: float = Field(default=7.83, ge=0.1, le=100.0)
    envelope_depth: float = Field(default=0.15, ge=0.0, le=1.0)
    alpha: float = Field(default=1.0, ge=0.0, le=2.0)
    center_hz: float = Field(default=220.0, ge=40.0, le=8_000.0)
    q_factor: float = Field(default=4.0, ge=0.5, le=24.0)
    velvet_density_hz: float = Field(default=1_800.0, ge=100.0, le=8_000.0)
    velvet_mix: float = Field(default=0.35, ge=0.0, le=1.0)
    interaural_phase_offset_rad: float = Field(default=0.0, ge=-math.pi, le=math.pi)
    seed: int = Field(default=0x5F3759DF, ge=0, le=2**53 - 1)
    duration_s: float = Field(default=4.0, gt=0.0, le=30.0)
    sample_rate_hz: Literal[44_100, 48_000] = 48_000
    bit_depth: Literal[16, 24, 32] = 24
    target_lufs: float = Field(default=DEFAULT_TARGET_LUFS, ge=-36.0, le=-6.0)
    ceiling_dbtp: float = Field(default=DEFAULT_CEILING_DBTP, ge=-12.0, le=-0.1)
    reference_spl_dba: float = Field(default=DEFAULT_REFERENCE_SPL_DBA, ge=60.0, le=120.0)

    @model_validator(mode="after")
    def validate_frame_budget(self) -> FunctionalCarrierRenderRequest:
        """Keep rendered frame counts positive and inside the 2,000,000-frame cap."""
        frames = int(round(self.duration_s * self.sample_rate_hz))
        if frames <= 0 or frames > 2_000_000:
            raise ValueError("functional carrier render exceeds the 2,000,000-frame budget")
        return self


class AcousticDoseProjectionRequest(BaseModel):
    """Bounded analytical `LEX,8h` and daily safe-listening dose projection request."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")

    estimated_laeq_dba: float = Field(ge=0.0, le=140.0)
    elapsed_seconds: float = Field(gt=0.0, le=86_400.0)
    sample_rate_hz: int = Field(default=48_000, ge=8_000, le=192_000)
    reference_spl_dba: float = Field(default=DEFAULT_REFERENCE_SPL_DBA, ge=60.0, le=120.0)


@router.get(
    "/catalogue",
    summary="List claim-governed functional carrier tunings, voicings, and mastering bounds",
)
def get_functional_carrier_catalogue(user_id: UserId) -> dict[str, Any]:
    """Return functional carrier profiles with non-clinical claim classifications."""
    del user_id
    return functional_carrier_catalogue()


@router.post(
    "/render",
    summary="Render a `-16 LUFS` / `-1 dBTP` mastered functional carrier WAV",
)
def render_functional_carrier(
    body: FunctionalCarrierRenderRequest,
    user_id: UserId,
) -> Response:
    """Synthesize, normalise, and A-weight meter one functional stereo carrier."""
    del user_id
    frames = int(round(body.duration_s * body.sample_rate_hz))
    try:
        if body.mode == "harmonic_triad":
            left, right = generate_harmonic_triad(
                sample_rate_hz=body.sample_rate_hz,
                num_samples=frames,
                tuning=body.tuning,
                voicing=body.voicing,
                beat_hz=body.beat_hz,
                root_hz=body.root_hz,
                envelope_depth=body.envelope_depth,
            )
            claim_stage = TUNING_PROFILES[body.tuning].stage.value
        else:
            left, right = generate_velvet_pink_carrier(
                sample_rate_hz=body.sample_rate_hz,
                num_samples=frames,
                alpha=body.alpha,
                center_hz=body.center_hz,
                q_factor=body.q_factor,
                velvet_density_hz=body.velvet_density_hz,
                velvet_mix=body.velvet_mix,
                modulation_hz=body.beat_hz,
                modulation_depth=body.envelope_depth,
                interaural_phase_offset_rad=body.interaural_phase_offset_rad,
                seed=body.seed,
            )
            claim_stage = VELVET_PINK_GOVERNANCE.stage.value

        mastered = normalise_lufs_dbtp(
            left,
            right,
            body.sample_rate_hz,
            target_lufs=body.target_lufs,
            ceiling_dbtp=body.ceiling_dbtp,
        )
        dose = AcousticDoseTracker(
            body.sample_rate_hz,
            body.reference_spl_dba,
        ).ingest_stereo(mastered.left, mastered.right)
    except ValueError:
        raise HTTPException(
            status_code=422,
            detail=(
                "Requested functional carrier parameters fall outside the audible "
                "dichotic band or loudness envelope."
            ),
        ) from None

    wav = stereo_to_wav_bytes(
        mastered.left,
        mastered.right,
        sample_rate=body.sample_rate_hz,
        bit_depth=body.bit_depth,
    )
    laeq_header = (
        f"{dose.estimated_laeq_dba:.2f}" if dose.estimated_laeq_dba is not None else "silent"
    )
    return Response(
        content=wav,
        media_type="audio/wav",
        headers={
            "Cache-Control": "private, no-store",
            "X-Fluctara-Integrated-LUFS": f"{mastered.output_lufs:.2f}",
            "X-Fluctara-True-Peak-dBTP": f"{mastered.output_true_peak_dbtp:.2f}",
            "X-Fluctara-LAeq-dBA": laeq_header,
            "X-Fluctara-Claim-Stage": claim_stage,
        },
    )


@router.post(
    "/dose",
    summary="Project cumulative `LEX,8h` and daily `80 dBA` 8-hour acoustic dose",
)
def compute_acoustic_dose_projection(
    body: AcousticDoseProjectionRequest,
    user_id: UserId,
) -> dict[str, Any]:
    """Return uncalibrated nominal exposure metrics for a duration up to 24 hours."""
    del user_id
    return project_acoustic_dose(
        body.estimated_laeq_dba,
        body.elapsed_seconds,
        sample_rate_hz=body.sample_rate_hz,
        reference_spl_dba=body.reference_spl_dba,
    ).public_dict()
