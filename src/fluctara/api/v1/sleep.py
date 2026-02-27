# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for advanced sleep, circadian, and dream features."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from fluctara.sleep.engine import SleepEngine

router = APIRouter(prefix="/api/v1/sleep", tags=["sleep"])

_engine: SleepEngine | None = None


def _lazy() -> SleepEngine:
    global _engine
    if _engine is None:
        _engine = SleepEngine()
    return _engine


class StageUpdateRequest(BaseModel):
    stage: str = "n2"
    duration_min: float = 0.0


class CircadianRequest(BaseModel):
    user_id: str = "default"
    chronotype: str = "intermediate"
    wake_time: str = "07:00"
    sleep_time: str = "23:00"


class DreamReportRequest(BaseModel):
    dream_report: str = ""


@router.post("/sessions/start")
def start_sleep(target_stage: str = "n3"):
    return asdict(_lazy().start_sleep_session(target_stage))


@router.post("/sessions/{session_id}/stage")
def update_stage(session_id: str, req: StageUpdateRequest):
    result = _lazy().update_stage(session_id, req.stage, req.duration_min)
    if not result:
        raise HTTPException(404, "Session not found")
    return result


@router.post("/sessions/{session_id}/stop")
def stop_sleep(session_id: str):
    s = _lazy().stop_sleep_session(session_id)
    if not s:
        raise HTTPException(404, "Session not found")
    return asdict(s)


@router.get("/sessions/{session_id}")
def get_session(session_id: str):
    s = _lazy().get_sleep_session(session_id)
    if not s:
        raise HTTPException(404, "Session not found")
    return s


@router.get("/sessions")
def list_sessions(limit: int = 20):
    return {"sessions": _lazy().list_sleep_sessions(limit)}


@router.post("/circadian/profile")
def set_circadian(req: CircadianRequest):
    p = _lazy().set_circadian_profile(req.user_id, req.chronotype, req.wake_time, req.sleep_time)
    return asdict(p)


@router.get("/circadian/{user_id}")
def get_circadian(user_id: str):
    p = _lazy().get_circadian_profile(user_id)
    if not p:
        raise HTTPException(404, "Profile not found")
    return p


@router.get("/circadian/{user_id}/recommend")
def circadian_recommend(user_id: str, hour: int = 12):
    return _lazy().get_circadian_recommendation(user_id, hour)


@router.post("/dreams/start")
def start_dream(protocol: str = "lucid_induction"):
    return asdict(_lazy().start_dream_session(protocol))


@router.post("/dreams/{session_id}/cue")
def send_cue(session_id: str):
    result = _lazy().send_lucidity_cue(session_id)
    if not result:
        raise HTTPException(404, "Session not found")
    return result


@router.post("/dreams/{session_id}/stop")
def stop_dream(session_id: str, req: DreamReportRequest):
    s = _lazy().stop_dream_session(session_id, req.dream_report)
    if not s:
        raise HTTPException(404, "Session not found")
    return asdict(s)


@router.get("/dreams")
def list_dreams(limit: int = 20):
    return {"sessions": _lazy().list_dream_sessions(limit)}


@router.get("/stages")
def sleep_stages():
    from fluctara.sleep.engine import STAGE_FREQUENCIES

    return {
        "stages": {k.value: {"low_hz": v[0], "high_hz": v[1]} for k, v in STAGE_FREQUENCIES.items()}
    }
