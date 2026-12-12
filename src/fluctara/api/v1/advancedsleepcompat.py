# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Advanced Sleep Compatibility
"""Standalone-compatible Phase 39 advanced sleep routes.

The five audio routes are queued generators: they require an ``Idempotency-Key``,
reserve one ``audio_generations`` unit through the durable render queue and answer like
``/api/v1/audio`` generators (200 with the WAV, 202 while rendering, 429 at capacity).
Every parameter, including a session's ``additional_params``, is validated before
admission. The worker renders and seals each WAV block by block
(:mod:`fluctara.sleep.sleep_audio`). The chronotype and sleep-debt routes are plain JSON.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from fastapi import APIRouter, Body, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator

from fluctara.api.v1.audio_accounting import AudioResourceRoute
from fluctara.api.v1.audio_render_queue import RenderedStreamResponse, estimated_output_bytes
from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.audio.pcm_stream import PcmWavStream
from fluctara.sleep import sleep_audio
from fluctara.sleep.advanced_sleep_compat import (
    AdvancedSleepCompatService,
    get_advanced_sleep_compat_service,
)
from fluctara.sleep.sleep_audio import (
    MAX_SESSION_MINUTES,
    PowerNapTimeline,
    SleepStage,
    WakeBackToBedTimeline,
    frames_for_hours,
    frames_for_minutes,
)

router = APIRouter(prefix="/api/v3/advanced-sleep", tags=["advanced-sleep"])

Delivery = Literal["amplitude_modulation", "binaural"]


class SleepInductionRequest(BaseModel):
    """Duration and the stages a sleep induction glides between."""

    model_config = ConfigDict(allow_inf_nan=False)
    duration_minutes: float = Field(30, ge=15, le=60)
    start_stage: Literal["wake", "n1", "n2"] = "wake"
    end_stage: Literal["n1", "n2", "n3"] = "n2"


class RemEnhancementRequest(BaseModel):
    """Duration of a REM enhancement render."""

    model_config = ConfigDict(allow_inf_nan=False)
    duration_minutes: float = Field(60, ge=30, le=120)


class LucidDreamRequest(BaseModel):
    """Wake and return phases of a wake-back-to-bed render and its rhythm delivery."""

    wake_duration: int = Field(30, ge=15, le=60)
    return_duration: int = Field(60, ge=30, le=120)
    delivery: Delivery = Field(
        "amplitude_modulation",
        description="Rhythm as loudness modulation (mono) or as the L/R difference (stereo).",
    )


class PowerNapRequest(BaseModel):
    """Duration of a power nap in whole minutes."""

    duration_minutes: int = Field(20, ge=10, le=30)


class ChronotypeAssessmentRequest(BaseModel):
    """Morningness-eveningness score and optional stated preferences."""

    meq_score: int = Field(50, ge=16, le=86)
    wake_time_preference: str | None = None
    sleep_time_preference: str | None = None


class _InductionParams(BaseModel):
    """Stages of a sleep-induction session; any stage may start or end it."""

    model_config = ConfigDict(extra="ignore")
    start_stage: SleepStage = SleepStage.WAKE
    end_stage: SleepStage = SleepStage.N2


class _WakeBackToBedParams(BaseModel):
    """Phases and delivery of a wake-back-to-bed session, bounded like ``/dream/lucid``."""

    model_config = ConfigDict(extra="ignore")
    wake_duration: int = Field(30, ge=15, le=60)
    return_duration: int = Field(60, ge=30, le=120)
    delivery: Delivery = "amplitude_modulation"


class _RealityCheckParams(BaseModel):
    """Minutes between the cues of a reality-check session."""

    model_config = ConfigDict(extra="ignore", allow_inf_nan=False)
    interval: float = Field(30.0, ge=5, le=120)


_SESSION_PARAMS: dict[str, type[BaseModel]] = {
    "sleep_induction": _InductionParams,
    "wbtb": _WakeBackToBedParams,
    "reality_check": _RealityCheckParams,
}


class SleepSessionRequest(BaseModel):
    """A session type, its duration and the parameters that type reads."""

    model_config = ConfigDict(allow_inf_nan=False)
    session_type: Literal[
        "sleep_induction", "rem_enhancement", "wbtb", "power_nap", "core_sleep", "reality_check"
    ] = "sleep_induction"
    duration_minutes: float = Field(30, ge=10, le=MAX_SESSION_MINUTES)
    additional_params: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validated_params(self) -> SleepSessionRequest:
        """Validate the parameters the session type reads and keep only those."""
        params = _SESSION_PARAMS.get(self.session_type)
        self.additional_params = (
            {} if params is None else params.model_validate(self.additional_params).model_dump()
        )
        return self


def _service() -> AdvancedSleepCompatService:
    """Return the process-wide advanced sleep service."""
    return get_advanced_sleep_compat_service()


def _rate() -> int:
    """Return the sample rate the service renders at."""
    return _service().sample_rate


def _wav_response(stream: PcmWavStream, filename: str) -> RenderedStreamResponse:
    """Return a measured WAV that a render worker seals block by block."""
    return RenderedStreamResponse(
        stream.iter_bytes(),
        media_type="audio/wav",
        content_length=stream.content_length,
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


def _queued(path: str, endpoint: Callable[..., RenderedStreamResponse]) -> None:
    """Register ``endpoint`` as a queued, accounted POST generator at ``path``."""
    router.add_api_route(path, endpoint, methods=["POST"], route_class_override=AudioResourceRoute)


def _bad_request(exc: Exception) -> HTTPException:
    """Turn a validation error into a 400 response."""
    return HTTPException(status_code=400, detail=str(exc))


@router.get("/status")
def advanced_sleep_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Report the service status, session types, chronotypes and schedules."""
    return {"available": True, "status": _service().get_status()}


def _induction_bytes(req: SleepInductionRequest) -> int:
    """Return the exact WAV size of a sleep induction."""
    return sleep_audio.wav_bytes(frames_for_minutes(req.duration_minutes, _rate()))


@estimated_output_bytes(_induction_bytes)
def generate_sleep_induction(
    req: SleepInductionRequest,
    user_id: str = Depends(get_current_user_id),
) -> RenderedStreamResponse:
    """Stream a sleep induction WAV."""
    stream = sleep_audio.render_sleep_induction(
        duration_minutes=req.duration_minutes,
        start_stage=SleepStage(req.start_stage),
        end_stage=SleepStage(req.end_stage),
        sample_rate=_rate(),
    )
    return _wav_response(stream, f"sleep_induction_{req.duration_minutes}min.wav")


_queued("/induction", generate_sleep_induction)


@router.post("/chronotype/assess")
def assess_chronotype(
    request: ChronotypeAssessmentRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Classify a morningness-eveningness score as a chronotype with its daily profile."""
    return _service().assess_chronotype(request.meq_score)


@router.post("/chronotype/protocol")
def get_chronotype_protocol(
    chronotype: str = Query(...),
    goal: str = Query("sleep"),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the listening protocol for a chronotype, goal and the current hour."""
    try:
        return _service().get_chronotype_protocol(chronotype, goal)
    except ValueError as exc:
        raise _bad_request(exc) from exc


def _rem_bytes(req: RemEnhancementRequest) -> int:
    """Return the exact WAV size of a REM enhancement."""
    return sleep_audio.wav_bytes(frames_for_minutes(req.duration_minutes, _rate()))


@estimated_output_bytes(_rem_bytes)
def generate_rem_enhancement(
    req: RemEnhancementRequest = Query(),
    user_id: str = Depends(get_current_user_id),
) -> RenderedStreamResponse:
    """Stream a REM enhancement WAV."""
    stream = sleep_audio.render_rem_enhancement(
        duration_minutes=req.duration_minutes, sample_rate=_rate()
    )
    return _wav_response(stream, f"rem_enhancement_{req.duration_minutes}min.wav")


_queued("/dream/rem-enhancement", generate_rem_enhancement)


def _lucid_bytes(req: LucidDreamRequest) -> int:
    """Return the exact WAV size of a wake-back-to-bed render."""
    timeline = WakeBackToBedTimeline.of(req.wake_duration, req.return_duration, _rate())
    return sleep_audio.wav_bytes(timeline.frames)


@estimated_output_bytes(_lucid_bytes)
def generate_lucid_dream_audio(
    req: LucidDreamRequest = Query(),
    user_id: str = Depends(get_current_user_id),
) -> RenderedStreamResponse:
    """Stream a wake-back-to-bed WAV."""
    stream = sleep_audio.render_wake_back_to_bed(
        wake_minutes=req.wake_duration,
        return_minutes=req.return_duration,
        delivery=req.delivery,
        sample_rate=_rate(),
    )
    filename = f"wbtb_lucid_{req.wake_duration}_{req.return_duration}min.wav"
    return _wav_response(stream, filename)


_queued("/dream/lucid", generate_lucid_dream_audio)


def _power_nap_bytes(req: PowerNapRequest) -> int:
    """Return the exact WAV size of a power nap."""
    return sleep_audio.wav_bytes(PowerNapTimeline.of(req.duration_minutes, _rate()).frames)


@estimated_output_bytes(_power_nap_bytes)
def generate_power_nap(
    req: PowerNapRequest = Query(),
    user_id: str = Depends(get_current_user_id),
) -> RenderedStreamResponse:
    """Stream a power nap WAV."""
    stream = sleep_audio.render_power_nap(
        duration_minutes=req.duration_minutes, sample_rate=_rate()
    )
    return _wav_response(stream, f"power_nap_{req.duration_minutes}min.wav")


_queued("/polyphasic/power-nap", generate_power_nap)


def _session_frames(req: SleepSessionRequest, sample_rate: int) -> int:
    """Return the frames the requested session renders."""
    params = req.additional_params
    if req.session_type == "wbtb":
        timeline = WakeBackToBedTimeline.of(
            params["wake_duration"], params["return_duration"], sample_rate
        )
        return timeline.frames
    if req.session_type == "power_nap":
        return PowerNapTimeline.of(int(req.duration_minutes), sample_rate).frames
    if req.session_type in {"core_sleep", "reality_check"}:
        return frames_for_hours(req.duration_minutes / 60.0, sample_rate)
    return frames_for_minutes(req.duration_minutes, sample_rate)


def _session_stream(req: SleepSessionRequest, sample_rate: int) -> PcmWavStream:
    """Render the requested session with the parameters its type reads."""
    params = req.additional_params
    if req.session_type == "sleep_induction":
        return sleep_audio.render_sleep_induction(
            duration_minutes=req.duration_minutes,
            start_stage=params["start_stage"],
            end_stage=params["end_stage"],
            sample_rate=sample_rate,
        )
    if req.session_type == "rem_enhancement":
        return sleep_audio.render_rem_enhancement(
            duration_minutes=req.duration_minutes, sample_rate=sample_rate
        )
    if req.session_type == "wbtb":
        return sleep_audio.render_wake_back_to_bed(
            wake_minutes=params["wake_duration"],
            return_minutes=params["return_duration"],
            delivery=params["delivery"],
            sample_rate=sample_rate,
        )
    if req.session_type == "power_nap":
        return sleep_audio.render_power_nap(
            duration_minutes=int(req.duration_minutes), sample_rate=sample_rate
        )
    if req.session_type == "core_sleep":
        return sleep_audio.render_core_sleep(
            duration_hours=req.duration_minutes / 60.0, sample_rate=sample_rate
        )
    return sleep_audio.render_reality_check(
        interval_minutes=params["interval"],
        duration_hours=req.duration_minutes / 60.0,
        sample_rate=sample_rate,
    )


def _session_bytes(req: SleepSessionRequest) -> int:
    """Return the exact WAV size of a sleep session."""
    return sleep_audio.wav_bytes(_session_frames(req, _rate()))


@estimated_output_bytes(_session_bytes)
def generate_sleep_session(
    req: SleepSessionRequest,
    user_id: str = Depends(get_current_user_id),
) -> RenderedStreamResponse:
    """Stream a sleep session WAV of the requested type."""
    stream = _session_stream(req, _rate())
    return _wav_response(stream, f"{req.session_type}_{req.duration_minutes}min.wav")


_queued("/session", generate_sleep_session)


@router.post("/debt/calculate")
def calculate_sleep_debt(
    sleep_history: list[dict[str, Any]] = Body(...),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Estimate sleep debt from up to seven recent, self-reported nights.

    Non-empty histories require the caller's explicit biometric consent. An empty
    list contains no personal report. Each calculation uses only this request.
    """
    if sleep_history:
        require_biometric_choice(user_id)
    try:
        return _service().calculate_sleep_debt(sleep_history)
    except (ValueError, TypeError, OverflowError):
        raise HTTPException(400, "Sleep hours must be 0 to 24 and quality 0 to 1.") from None
