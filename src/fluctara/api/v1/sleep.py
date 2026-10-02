# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sleep
"""Authenticated reported sleep/dream records and editorial clock-only choices.

Routes record caller declarations, never detected sleep, measured hormone levels
or emitted cues. Record writes keep existing sealed GenericStore persistence;
foreign and missing record IDs both return404. Completed/concurrent conflicts
return409; validation rejects malformed inputs before state changes.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db
from fluctara.sleep.observations import (
    STAGE_FREQUENCIES,
    DreamProtocol,
    SleepRecordConflict,
    SleepStage,
    validate_profile,
)
from fluctara.sleep.orm_store import ORMSleepStore

router = APIRouter(prefix="/api/v1/sleep", tags=["sleep"])
RecordId = Annotated[str, Path(min_length=1, max_length=128, pattern=r"^[a-zA-Z0-9_-]+$")]
"""Bounded existing or new record ID; no caller ownership is encoded in its value."""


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
    """Optional caller narrative, bounded to8000Unicode characters."""

    model_config = ConfigDict(extra="forbid")
    dream_report: str = Field("", max_length=8000)


@router.post("/sessions/start")
def start_sleep(
    target_stage: SleepStage = Query(SleepStage.N3),
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> dict[str, Any]:
    """Create a reported-stage document; no physiological session or audio starts."""
    return eng.start_sleep_session(target_stage.value, owner=user_id)


@router.post("/sessions/{session_id}/stage")
def update_stage(
    session_id: RecordId,
    req: StageUpdateRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> dict[str, Any]:
    """Append reported minutes, with an explicitly editorial catalogue tone in Hz."""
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
    return _mutation(lambda: eng.stop_sleep_session(session_id, owner=user_id))


@router.get("/sessions/{session_id}")
def get_session(
    session_id: RecordId,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> dict[str, Any]:
    """Read an independent source-labelled record; absent/foreign both return404."""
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
    """List up to100owner documents, newest first, with no inferred measurements."""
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
    return eng.start_dream_session(protocol.value, owner=user_id)


@router.post("/dreams/{session_id}/cue")
def send_cue(
    session_id: RecordId,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> dict[str, Any]:
    """Record explicit intent and return output_emitted=false, never a delivery receipt."""
    return _mutation(lambda: eng.send_lucidity_cue(session_id, owner=user_id))


@router.post("/dreams/{session_id}/stop")
def stop_dream(
    session_id: RecordId,
    req: DreamReportRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> dict[str, Any]:
    """Freeze a caller narrative; identical repeat completion preserves the record."""
    return _mutation(lambda: eng.stop_dream_session(session_id, req.dream_report, owner=user_id))


@router.get("/dreams")
def list_dreams(
    limit: int = Query(20, ge=1, le=100),
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> dict[str, Any]:
    """List source-labelled journal records; a request count is not an emitted signal."""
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
