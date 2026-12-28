# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sleep
"""Authenticated sleep records, sleep-audio synthesis, and 24-hour TMR endpoints.

Journal routes record caller declarations without inferring physiology. Audio
synthesis streams bounded stereo WAV slices metered through active eight-hour
``X-Fluctara-Listening-Admission`` leases. Targeted Memory Reactivation (TMR)
plans and morning recall logs are sealed at rest, default to EEG-gated replay
via :class:`fluctara.sleep.sleep_gate.UnifiedSleepCueGate` (``PUR-BIOMETRIC``
gated), keep open-loop cueing OFF by default unless explicitly opted in with
sleep-disturbance warning acknowledgement, and enforce hard relative
(``<= -12 dB``), absolute (``<= -24 dBFS``), and cosine ramp (``>= 500 ms``)
caps fail-closed.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from fluctara.api.v1._biometric_write import reserve_biometric_write
from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import biometric_choice_given, require_biometric_choice
from fluctara.db.deps import Session, get_db
from fluctara.privacy.cleanup_reads import unavailable
from fluctara.sleep.observations import (
    STAGE_FREQUENCIES,
    DreamProtocol,
    SleepRecordConflict,
    SleepStage,
    validate_profile,
)
from fluctara.sleep.orm_store import ORMSleepStore
from fluctara.sleep.sleep_audio import (
    SAMPLE_RATE,
    render_sleep_audio_slice,
    render_tmr_cue,
)
from fluctara.sleep.sleep_audio import (
    SleepStage as AudioSleepStage,
)
from fluctara.sleep.sleep_gate import SleepCueGateConfig
from fluctara.sleep.tmr import (
    MAX_SLEEP_SESSION_SECONDS,
    MAX_SLEEP_SLICE_SECONDS,
    MAX_TMR_LABEL_CHARS,
    MAX_TMR_NOTES_CHARS,
    SLEEP_AUDIO_EVIDENCE_CLASS,
    TMR_EVIDENCE_CLASS,
    TMR_GATE_AROUSAL_COOLDOWN_SECONDS,
    TMR_GATE_MIN_SUSTAINED_N2_N3_SECONDS,
    TMR_MAX_ABSOLUTE_DBFS,
    TMR_MAX_BED_DBFS,
    TMR_MAX_DURATION_MS,
    TMR_MAX_RELATIVE_DB,
    TMR_MIN_ABSOLUTE_DBFS,
    TMR_MIN_BED_DBFS,
    TMR_MIN_DURATION_MS,
    TMR_MIN_RAMP_MS,
    TMR_MIN_RELATIVE_DB,
    ArousalCooldownActiveError,
    TmrCueId,
    TmrGateSessionRegistry,
    TmrReplayMode,
    TmrSafetyBounds,
    tmr_catalogue_payload,
)

router = APIRouter(prefix="/api/v1/sleep", tags=["sleep"])
RecordId = Annotated[str, Path(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_-]+$")]
"""Bounded existing or new record ID; no caller ownership is encoded in its value."""

SleepAudioSessionType = Literal[
    "sleep_induction",
    "rem_enhancement",
    "wbtb",
    "power_nap",
    "core_sleep",
    "reality_check",
    "tmr_cue",
]


def _engine(db: Session = Depends(get_db)) -> ORMSleepStore:
    """Construct a real request-scoped persistent record store."""
    return ORMSleepStore(db=db)


def _mutation(operation: Callable[[], dict[str, Any] | None]) -> dict[str, Any]:
    """Translate record lifecycle/concurrency conflicts without swallowing SQL failures."""
    try:
        result = operation()
    except SleepRecordConflict as exc:
        raise HTTPException(409, str(exc)) from None
    if result is None:
        raise HTTPException(404, "Session not found")
    return result


class StageUpdateRequest(BaseModel):
    """Caller-declared stage and finite minutes for this appended report.

    ``duration_min`` refers to the supplied stage. No automatic prior-stage
    duration, wearable measurement, or output delivery is inferred.
    """

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    stage: SleepStage = SleepStage.N2
    duration_min: float = Field(
        0.0, ge=0.0, le=1440.0, description="Reported minutes in the supplied stage"
    )


class CircadianRequest(BaseModel):
    """Self-described chronotype and civil HH:MM preferences; no account field."""

    model_config = ConfigDict(extra="forbid")
    chronotype: Literal["early", "morning", "intermediate", "late", "evening"] = "intermediate"
    wake_time: str = Field(
        "07:00",
        pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$",
        description="Caller-declared HH:MM wake preference",
    )
    sleep_time: str = Field(
        "23:00",
        pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$",
        description="Caller-declared HH:MM sleep preference",
    )

    @model_validator(mode="after")
    def distinct_clock_preferences(self) -> CircadianRequest:
        """Reject equal times instead of inventing an awake/sleep interval."""
        validate_profile(self.chronotype, self.wake_time, self.sleep_time)
        return self


class DreamReportRequest(BaseModel):
    """Optional caller narrative, bounded to 8000 Unicode characters."""

    model_config = ConfigDict(extra="forbid")
    dream_report: str = Field("", max_length=8000)


class TmrSafetyBoundsRequest(BaseModel):
    """Acoustic safety caps enforced fail-closed for TMR plans and audio renders."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    bed_dbfs: float = Field(-20.0, ge=TMR_MIN_BED_DBFS, le=TMR_MAX_BED_DBFS)
    relative_db: float = Field(TMR_MAX_RELATIVE_DB, ge=TMR_MIN_RELATIVE_DB, le=TMR_MAX_RELATIVE_DB)
    absolute_dbfs: float = Field(
        TMR_MAX_ABSOLUTE_DBFS, ge=TMR_MIN_ABSOLUTE_DBFS, le=TMR_MAX_ABSOLUTE_DBFS
    )
    ramp_ms: float = Field(TMR_MIN_RAMP_MS, ge=TMR_MIN_RAMP_MS, le=TMR_MAX_DURATION_MS / 2.0)
    duration_ms: float = Field(2000.0, ge=TMR_MIN_DURATION_MS, le=TMR_MAX_DURATION_MS)

    @model_validator(mode="after")
    def check_bounds(self) -> TmrSafetyBoundsRequest:
        """Ensure duration accommodates both onset and offset cosine ramps."""
        self.to_bounds().validate()
        return self

    def to_bounds(self) -> TmrSafetyBounds:
        """Convert request fields into immutable :class:`TmrSafetyBounds`."""
        return TmrSafetyBounds(
            bed_dbfs=self.bed_dbfs,
            relative_db=self.relative_db,
            absolute_dbfs=self.absolute_dbfs,
            ramp_ms=self.ramp_ms,
            duration_ms=self.duration_ms,
        )


def _default_tmr_bounds() -> TmrSafetyBoundsRequest:
    """Return default fail-closed acoustic bounds for TMR plans and renders."""
    return TmrSafetyBoundsRequest(
        bed_dbfs=-20.0,
        relative_db=TMR_MAX_RELATIVE_DB,
        absolute_dbfs=TMR_MAX_ABSOLUTE_DBFS,
        ramp_ms=TMR_MIN_RAMP_MS,
        duration_ms=2000.0,
    )


class SleepAudioRenderRequest(BaseModel):
    """Parameters for bounded sleep-audio synthesis or capped TMR cue rendering."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    session_type: SleepAudioSessionType = "sleep_induction"
    duration_seconds: float = Field(60.0, ge=1.0, le=MAX_SLEEP_SESSION_SECONDS)
    offset_seconds: float = Field(0.0, ge=0.0, lt=MAX_SLEEP_SESSION_SECONDS)
    chunk_seconds: float = Field(8.0, ge=0.25, le=MAX_SLEEP_SLICE_SECONDS)
    start_stage: Literal["wake", "n1", "n2", "n3", "rem"] = "wake"
    end_stage: Literal["wake", "n1", "n2", "n3", "rem"] = "n3"
    delivery: Literal["amplitude_modulation", "binaural"] = "binaural"
    interval_minutes: float = Field(15.0, ge=0.5, le=120.0)
    sample_rate: int = Field(SAMPLE_RATE, ge=8000, le=48000)
    plan_id: str | None = Field(None, min_length=1, max_length=64)
    cue_id: TmrCueId = TmrCueId.SOFT_CHIME_C4
    cue_context: Literal["daytime_audition", "open_loop_sleep", "gated_sleep"] = "daytime_audition"
    open_loop_opt_in: bool = False
    open_loop_warning_acknowledged: bool = False
    tmr_bounds: TmrSafetyBoundsRequest = Field(default_factory=_default_tmr_bounds)

    @model_validator(mode="after")
    def validate_render_contract(self) -> SleepAudioRenderRequest:
        """Enforce slice range, plan binding, and open-loop opt-in guardrails fail-closed."""
        if self.session_type != "tmr_cue" and self.offset_seconds >= self.duration_seconds:
            raise ValueError("offset_seconds must be strictly less than duration_seconds")
        if (
            self.session_type == "tmr_cue"
            and self.cue_context == "open_loop_sleep"
            and (not self.open_loop_opt_in or not self.open_loop_warning_acknowledged)
        ):
            raise ValueError(
                "Open-loop sleep cueing is off by default and requires explicit opt-in "
                "and sleep-disturbance warning acknowledgement"
            )
        if (
            self.session_type == "tmr_cue"
            and self.cue_context in {"gated_sleep", "open_loop_sleep"}
            and not self.plan_id
        ):
            raise ValueError("Overnight TMR cue delivery must bind to a saved TMR plan_id")
        return self


class TmrPlanCreateRequest(BaseModel):
    """Request to create a sealed-at-rest 24-hour Targeted Memory Reactivation plan."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    cue_id: TmrCueId = TmrCueId.SOFT_CHIME_C4
    learning_label: str = Field(..., min_length=1, max_length=MAX_TMR_LABEL_CHARS)
    mode: TmrReplayMode = TmrReplayMode.GATED_EEG
    open_loop_opt_in: bool = False
    open_loop_warning_acknowledged: bool = False
    safety_bounds: TmrSafetyBoundsRequest = Field(default_factory=_default_tmr_bounds)

    @model_validator(mode="after")
    def validate_open_loop_gate(self) -> TmrPlanCreateRequest:
        """Refuse open-loop plans unless both opt-in and warning acknowledgement are explicit."""
        if not self.learning_label.strip():
            raise ValueError("learning_label must not be blank")
        if self.mode == TmrReplayMode.OPEN_LOOP and (
            not self.open_loop_opt_in or not self.open_loop_warning_acknowledged
        ):
            raise ValueError(
                "Open-loop TMR cueing is off by default and requires explicit opt-in "
                "and sleep-disturbance warning acknowledgement"
            )
        return self


class TmrGateEvaluateRequest(BaseModel):
    """Causal EEG/IMU block evaluated against the shared N2/N3 arousal-veto gate."""

    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    eeg_uv: list[float] = Field(..., min_length=1, max_length=65536)
    imu_delta_g: list[float] | None = Field(None, max_length=65536)
    sample_rate_hz: float = Field(256.0, ge=64.0, le=1024.0)
    reset_gate: bool = False

    @model_validator(mode="after")
    def validate_lengths(self) -> TmrGateEvaluateRequest:
        """Reject mismatched IMU and EEG sample lengths before calling Rust DSP."""
        if self.imu_delta_g is not None and len(self.imu_delta_g) != len(self.eeg_uv):
            raise ValueError("imu_delta_g must match eeg_uv length")
        return self


class TmrRecallLogRequest(BaseModel):
    """Morning recall journal entry paired with a 24-hour TMR plan."""

    model_config = ConfigDict(extra="forbid")
    recall_notes: str = Field("", max_length=MAX_TMR_NOTES_CHARS)
    confidence_rating: int = Field(3, ge=1, le=5)
    sleep_disrupted: bool = False


@router.post("/sessions/start")
def start_sleep(
    target_stage: SleepStage = Query(SleepStage.N3),
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> dict[str, Any]:
    """Create a reported-stage document; no physiological session or audio starts."""
    reserve_biometric_write(user_id, lambda: eng.reserve(user_id))
    return eng.start_sleep_session(target_stage.value, owner=user_id)


@router.post("/sessions/{session_id}/stage")
def update_stage(
    session_id: RecordId,
    req: StageUpdateRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> dict[str, Any]:
    """Append reported minutes, with an explicitly editorial catalogue tone in Hz."""
    reserve_biometric_write(user_id, lambda: eng.reserve(user_id))
    return _mutation(
        lambda: eng.update_stage(session_id, req.stage.value, req.duration_min, owner=user_id)
    )


@router.post("/sessions/{session_id}/stop")
def stop_sleep(
    session_id: RecordId,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> dict[str, Any]:
    """Complete the caller's record once; repeated stop preserves its timestamp."""
    reserve_biometric_write(user_id, lambda: eng.reserve(user_id))
    return _mutation(lambda: eng.stop_sleep_session(session_id, owner=user_id))


@router.get("/sessions/{session_id}")
def get_session(
    session_id: RecordId,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> dict[str, Any]:
    """Read an independent source-labelled record; absent/foreign both return 404."""
    require_biometric_choice(user_id)
    result = eng.get_sleep_session(session_id, owner=user_id)
    if result is None:
        raise HTTPException(404, "Session not found")
    return result


@router.get("/sessions")
def list_sessions(
    limit: int = Query(20, ge=1, le=100),
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> dict[str, Any]:
    """List up to 100 owner documents, newest first, with no inferred measurements."""
    require_biometric_choice(user_id)
    return {"sessions": eng.list_sleep_sessions(limit, owner=user_id)}


@router.post("/circadian/profile")
def set_circadian(
    req: CircadianRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> dict[str, Any]:
    """Save caller preferences, leaving hormone, nap and light measurements unknown."""
    return eng.set_circadian_profile(user_id, req.chronotype, req.wake_time, req.sleep_time)


@router.get("/circadian")
def get_circadian(
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> dict[str, Any] | None:
    """Read preferences or null when absent; never migrate a row during this GET."""
    return eng.get_circadian_profile(user_id)


@router.get("/circadian/recommend")
def circadian_recommend(
    user_id: str = Depends(get_current_user_id),
    hour: int = Query(12, ge=0, le=23),
    eng: ORMSleepStore = Depends(_engine),
) -> dict[str, Any]:
    """Return clock-rule tone choices with explicit provenance and no output action."""
    return eng.get_circadian_recommendation(user_id, hour)


@router.post("/dreams/start")
def start_dream(
    protocol: DreamProtocol = Query(DreamProtocol.LUCID_INDUCTION),
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> dict[str, Any]:
    """Open a journal intent, with unknown REM and no automatic cue or playback."""
    reserve_biometric_write(user_id, lambda: eng.reserve(user_id))
    return eng.start_dream_session(protocol.value, owner=user_id)


@router.post("/dreams/{session_id}/cue")
def send_cue(
    session_id: RecordId,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> dict[str, Any]:
    """Record explicit intent and return output_emitted=false, never a delivery receipt."""
    reserve_biometric_write(user_id, lambda: eng.reserve(user_id))
    return _mutation(lambda: eng.send_lucidity_cue(session_id, owner=user_id))


@router.post("/dreams/{session_id}/stop")
def stop_dream(
    session_id: RecordId,
    req: DreamReportRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> dict[str, Any]:
    """Freeze a caller narrative; identical repeat completion preserves the record."""
    reserve_biometric_write(user_id, lambda: eng.reserve(user_id))
    return _mutation(lambda: eng.stop_dream_session(session_id, req.dream_report, owner=user_id))


@router.get("/dreams")
def list_dreams(
    limit: int = Query(20, ge=1, le=100),
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> dict[str, Any]:
    """List source-labelled journal records; a request count is not an emitted signal."""
    require_biometric_choice(user_id)
    return {"sessions": eng.list_dream_sessions(limit, owner=user_id)}


@router.get("/stages")
def sleep_stages() -> dict[str, Any]:
    """Return exact declared catalogue ranges in Hz, with unqualified editorial origin."""
    return {
        "stages": {
            key.value: {"low_hz": value[0], "high_hz": value[1]}
            for key, value in STAGE_FREQUENCIES.items()
        },
        "frequency_source": "editorial_catalogue",
        "physiological_measurement": False,
    }


_TMR_GATE_REGISTRY = TmrGateSessionRegistry()


def get_tmr_gate_registry() -> TmrGateSessionRegistry:
    """Return the stateful per-(owner, plan_id) TMR causal sleep-cue gate registry."""
    return _TMR_GATE_REGISTRY


def forget_tmr_gate_sessions(user_id: str, db: Session) -> int:
    """Evict all in-memory causal EEG/IMU sleep-cue gate sessions owned by ``user_id``."""
    del db
    return _TMR_GATE_REGISTRY.evict_owner(user_id)


def _plan_safety_bounds(plan: dict[str, Any]) -> TmrSafetyBounds:
    """Reconstruct validated :class:`TmrSafetyBounds` from a stored TMR plan record."""
    sb = plan["safety_bounds"]
    return TmrSafetyBounds(
        bed_dbfs=float(sb["bed_dbfs"]),
        relative_db=float(sb["relative_db"]),
        absolute_dbfs=float(sb["absolute_dbfs"]),
        ramp_ms=float(sb["ramp_ms"]),
        duration_ms=float(sb["duration_ms"]),
    ).validate()


@router.post("/audio/render")
def render_sleep_audio(
    req: SleepAudioRenderRequest,
    request: Request,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> StreamingResponse:
    """Stream a bounded sleep-audio slice or plan-bound safety-capped TMR cue WAV.

    Overnight ``gated_sleep`` cues require ``PUR-BIOMETRIC`` consent, an owned
    ``gated_eeg`` plan, and a live admitted decision from the stateful causal
    sleep-stage veto gate (returning HTTP 409 on any veto or missing/stale gate
    evaluation). Overnight ``open_loop_sleep`` cues must bind to an owned plan
    with recorded opt-in and sleep-disturbance warning acknowledgement.

    When paired with an active ``X-Fluctara-Listening-Admission`` lease header,
    quota middleware meters the exact validated rendered slice duration after
    2xx response generation via ``X-Fluctara-Sleep-Slice-Seconds``.
    """
    if req.session_type == "tmr_cue":
        cue_id = req.cue_id
        bounds = req.tmr_bounds.to_bounds()
        if req.cue_context == "gated_sleep":
            require_biometric_choice(user_id)
            assert req.plan_id is not None
            plan = eng.get_tmr_plan(req.plan_id, owner=user_id)
            if plan is None:
                raise HTTPException(404, "TMR plan not found")
            if plan["mode"] != TmrReplayMode.GATED_EEG.value:
                raise HTTPException(409, "TMR plan is not configured for gated EEG replay")
            admitted, veto_reason, snap = _TMR_GATE_REGISTRY.check_overnight_admission(
                user_id, req.plan_id
            )
            if not admitted:
                raise HTTPException(
                    status_code=409,
                    detail={
                        "vetoed": True,
                        "veto_reason": veto_reason,
                        "plan_id": req.plan_id,
                        "gate": snap,
                    },
                )
            cue_id = TmrCueId(plan["cue_id"])
            bounds = _plan_safety_bounds(plan)
        elif req.cue_context == "open_loop_sleep":
            assert req.plan_id is not None
            plan = eng.get_tmr_plan(req.plan_id, owner=user_id)
            if plan is None:
                raise HTTPException(404, "TMR plan not found")
            if (
                plan["mode"] != TmrReplayMode.OPEN_LOOP.value
                or not plan.get("open_loop_opt_in")
                or not plan.get("open_loop_warning_acknowledged")
            ):
                raise HTTPException(
                    403,
                    "Open-loop sleep cue delivery requires a consent-bound open_loop TMR plan",
                )
            cue_id = TmrCueId(plan["cue_id"])
            bounds = _plan_safety_bounds(plan)

        stream = render_tmr_cue(
            cue_id=cue_id,
            bounds=bounds,
            sample_rate=req.sample_rate,
        )
        actual_seconds = stream.frame_count / float(stream.sample_rate)
        request.state.sleep_rendered_seconds = actual_seconds
        headers = {
            "Content-Length": str(stream.content_length),
            "Content-Disposition": f"inline; filename=tmr_{cue_id.value}.wav",
            "X-Fluctara-Sleep-Evidence-Class": TMR_EVIDENCE_CLASS,
            "X-Fluctara-Sleep-Peak-dBFS": f"{bounds.effective_peak_dbfs:.2f}",
            "X-Fluctara-Sleep-Slice-Seconds": f"{actual_seconds:.6f}",
        }
        return StreamingResponse(stream.iter_bytes(), media_type="audio/wav", headers=headers)

    stream = render_sleep_audio_slice(
        session_type=req.session_type,
        duration_seconds=req.duration_seconds,
        offset_seconds=req.offset_seconds,
        chunk_seconds=req.chunk_seconds,
        start_stage=AudioSleepStage(req.start_stage),
        end_stage=AudioSleepStage(req.end_stage),
        delivery=req.delivery,
        interval_minutes=req.interval_minutes,
        sample_rate=req.sample_rate,
    )
    actual_seconds = stream.frame_count / float(stream.sample_rate)
    request.state.sleep_rendered_seconds = actual_seconds
    peak_dbfs = 20.0 * math.log10(stream.peak or 1e-6)
    headers = {
        "Content-Length": str(stream.content_length),
        "Content-Disposition": f"inline; filename={req.session_type}.wav",
        "X-Fluctara-Sleep-Evidence-Class": SLEEP_AUDIO_EVIDENCE_CLASS,
        "X-Fluctara-Sleep-Peak-dBFS": f"{peak_dbfs:.2f}",
        "X-Fluctara-Sleep-Slice-Seconds": f"{actual_seconds:.6f}",
    }
    return StreamingResponse(stream.iter_bytes(), media_type="audio/wav", headers=headers)


@router.get("/tmr/plans")
def list_tmr_plans(
    limit: int = Query(20, ge=1, le=100),
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> dict[str, Any]:
    """List the caller's sealed 24-hour TMR plans along with cue presets and safety caps."""
    # Keep learning plans available during cleanup without exposing a prior report.
    show_recall = not unavailable(user_id, frozenset({"PUR-BIOMETRIC"})) and biometric_choice_given(
        user_id
    )
    plans = eng.list_tmr_plans(limit=limit, owner=user_id)
    if not show_recall:
        for plan in plans:
            plan["recall_logs"] = []
    return {"plans": plans, **tmr_catalogue_payload()}


@router.post("/tmr/plans")
def create_tmr_plan(
    req: TmrPlanCreateRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> dict[str, Any]:
    """Create a sealed-at-rest 24-hour TMR plan with default-OFF open-loop safety."""
    return eng.create_tmr_plan(
        cue_id=req.cue_id.value,
        learning_label=req.learning_label,
        mode=req.mode.value,
        open_loop_opt_in=req.open_loop_opt_in,
        open_loop_warning_acknowledged=req.open_loop_warning_acknowledged,
        bounds=req.safety_bounds.to_bounds(),
        owner=user_id,
    )


@router.post("/tmr/plans/{plan_id}/evaluate-gate")
def evaluate_tmr_gate(
    plan_id: RecordId,
    req: TmrGateEvaluateRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> dict[str, Any]:
    """Evaluate EEG/IMU samples through the shared causal N2/N3 arousal-veto gate."""
    require_biometric_choice(user_id)
    plan = eng.get_tmr_plan(plan_id, owner=user_id)
    if plan is None:
        raise HTTPException(404, "TMR plan not found")
    bounds = _plan_safety_bounds(plan)
    config = SleepCueGateConfig(
        sample_rate_hz=req.sample_rate_hz,
        min_sustained_n2_n3_seconds=TMR_GATE_MIN_SUSTAINED_N2_N3_SECONDS,
        arousal_cooldown_seconds=TMR_GATE_AROUSAL_COOLDOWN_SECONDS,
    )
    try:
        decision, gate_seq = _TMR_GATE_REGISTRY.evaluate(
            user_id,
            plan_id,
            req.eeg_uv,
            req.imu_delta_g,
            bounds=bounds,
            config=config,
            reset=req.reset_gate,
        )
    except ArousalCooldownActiveError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"plan_id": plan_id, "gate_seq": gate_seq, **decision.to_dict()}


@router.post("/tmr/plans/{plan_id}/recall")
def log_tmr_recall(
    plan_id: RecordId,
    req: TmrRecallLogRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> dict[str, Any]:
    """Append a sealed-at-rest morning recall log entry to an existing TMR plan."""
    reserve_biometric_write(user_id, lambda: eng.reserve(user_id))
    return _mutation(
        lambda: eng.log_tmr_recall(
            plan_id,
            recall_notes=req.recall_notes,
            confidence_rating=req.confidence_rating,
            sleep_disrupted=req.sleep_disrupted,
            owner=user_id,
        )
    )


@router.delete("/tmr/plans/{plan_id}")
def delete_tmr_plan(
    plan_id: RecordId,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> dict[str, Any]:
    """Erase an owner-scoped TMR plan and all associated sealed morning recall logs."""
    if not eng.delete_tmr_plan(plan_id, owner=user_id):
        raise HTTPException(404, "TMR plan not found")
    _TMR_GATE_REGISTRY.evict(user_id, plan_id)
    return {"plan_id": plan_id, "deleted": True}
