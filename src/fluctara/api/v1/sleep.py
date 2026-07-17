# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sleep
"""REST endpoints for advanced sleep, circadian, and dream features — ORM-backed."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db
from fluctara.sleep.orm_store import ORMSleepStore

router = APIRouter(prefix="/api/v1/sleep", tags=["sleep"])


def _engine(db: Session = Depends(get_db)) -> ORMSleepStore:
    return ORMSleepStore(db=db)


class StageUpdateRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    stage: str = "n2"
    duration_min: float = 0.0


class CircadianRequest(BaseModel):
    chronotype: str = "intermediate"
    wake_time: str = "07:00"
    sleep_time: str = "23:00"


class DreamReportRequest(BaseModel):
    dream_report: str = ""


@router.post("/sessions/start")
def start_sleep(
    target_stage: str = "n3",
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> Any:
    return eng.start_sleep_session(target_stage, owner=user_id)


@router.post("/sessions/{session_id}/stage")
def update_stage(
    session_id: str,
    req: StageUpdateRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> Any:
    result = eng.update_stage(session_id, req.stage, req.duration_min, owner=user_id)
    if not result:
        raise HTTPException(404, "Session not found")
    return result


@router.post("/sessions/{session_id}/stop")
def stop_sleep(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> Any:
    s = eng.stop_sleep_session(session_id, owner=user_id)
    if not s:
        raise HTTPException(404, "Session not found")
    return s


@router.get("/sessions/{session_id}")
def get_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> Any:
    s = eng.get_sleep_session(session_id, owner=user_id)
    if not s:
        raise HTTPException(404, "Session not found")
    return s


@router.get("/sessions")
def list_sessions(
    limit: int = 20,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> Any:
    return {"sessions": eng.list_sleep_sessions(limit, owner=user_id)}


@router.post("/circadian/profile")
def set_circadian(
    req: CircadianRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> Any:
    return eng.set_circadian_profile(user_id, req.chronotype, req.wake_time, req.sleep_time)


@router.get("/circadian")
def get_circadian(
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> Any:
    return eng.get_circadian_profile(user_id)


@router.get("/circadian/recommend")
def circadian_recommend(
    user_id: str = Depends(get_current_user_id),
    hour: int = 12,
    eng: ORMSleepStore = Depends(_engine),
) -> Any:
    return eng.get_circadian_recommendation(user_id, hour)


@router.post("/dreams/start")
def start_dream(
    protocol: str = "lucid_induction",
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> Any:
    return eng.start_dream_session(protocol, owner=user_id)


@router.post("/dreams/{session_id}/cue")
def send_cue(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> Any:
    result = eng.send_lucidity_cue(session_id, owner=user_id)
    if not result:
        raise HTTPException(404, "Session not found")
    return result


@router.post("/dreams/{session_id}/stop")
def stop_dream(
    session_id: str,
    req: DreamReportRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> Any:
    s = eng.stop_dream_session(session_id, req.dream_report, owner=user_id)
    if not s:
        raise HTTPException(404, "Session not found")
    return s


@router.get("/dreams")
def list_dreams(
    limit: int = 20,
    user_id: str = Depends(get_current_user_id),
    eng: ORMSleepStore = Depends(_engine),
) -> Any:
    return {"sessions": eng.list_dream_sessions(limit, owner=user_id)}


@router.get("/stages")
def sleep_stages() -> Any:
    from fluctara.sleep.suite import STAGE_FREQUENCIES

    return {
        "stages": {k.value: {"low_hz": v[0], "high_hz": v[1]} for k, v in STAGE_FREQUENCIES.items()}
    }
