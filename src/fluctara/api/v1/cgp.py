# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""CGP, space weather alerts, group sessions, educational, knowledge, coach, CGM API."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from fluctara.content.educational import EducationalEngine
    from fluctara.devices.metabolic.cgm_reports import CGMReportEngine
    from fluctara.intelligence.coach import BrainCoach
    from fluctara.intelligence.knowledge import KnowledgeBase
    from fluctara.sessions.group import GroupSessionManager


def _get_group_mgr() -> GroupSessionManager:
    global _group_mgr
    if _group_mgr is None:
        from fluctara.sessions.group import GroupSessionManager

        _group_mgr = GroupSessionManager()
    return _group_mgr


def _get_edu() -> EducationalEngine:
    global _edu
    if _edu is None:
        from fluctara.content.educational import EducationalEngine

        _edu = EducationalEngine()
    return _edu


def _get_kb() -> KnowledgeBase:
    global _kb
    if _kb is None:
        from fluctara.intelligence.knowledge import KnowledgeBase

        _kb = KnowledgeBase()
    return _kb


def _get_coach() -> BrainCoach:
    global _coach
    if _coach is None:
        from fluctara.intelligence.coach import BrainCoach

        _coach = BrainCoach()
    return _coach


def _get_cgm() -> CGMReportEngine:
    global _cgm
    if _cgm is None:
        from fluctara.devices.metabolic.cgm_reports import CGMReportEngine

        _cgm = CGMReportEngine()
    return _cgm


# --- CGP ---
cgp_router = APIRouter(prefix="/api/v1/cgp", tags=["cgp"])


@cgp_router.get("/score")
async def cgp_score() -> dict[str, Any]:
    from fluctara.cosmic.cgp import calculate_cgp

    return asdict(calculate_cgp())


@cgp_router.get("/temporal")
async def cgp_temporal(hours: int = 24, step: int = 1) -> list[dict[str, Any]]:
    from fluctara.cosmic.cgp import calculate_temporal_cgp

    scores = calculate_temporal_cgp(datetime.utcnow(), hours, step)
    return [asdict(s) for s in scores]


@cgp_router.get("/transits")
async def cgp_transits() -> list[dict[str, Any]]:
    from fluctara.cosmic.cgp import interpret_transits

    return [asdict(t) for t in interpret_transits()]


# --- Space Weather Alerts ---
sw_alerts_router = APIRouter(prefix="/api/v1/spaceweather/alerts", tags=["spaceweather"])


@sw_alerts_router.get("/evaluate")
async def sw_evaluate(kp: float = 3.0, solar_wind: float = 400.0) -> list[dict[str, Any]]:
    from fluctara.spaceweather.alerts import evaluate_alerts

    return [asdict(a) for a in evaluate_alerts(kp, solar_wind)]


class HRVKpRequest(BaseModel):
    readings: list[list[float]]


@sw_alerts_router.post("/hrv-correlation")
async def sw_hrv_correlation(req: HRVKpRequest) -> dict[str, Any]:
    from fluctara.spaceweather.alerts import correlate_hrv_kp

    pairs = [(r[0], r[1]) for r in req.readings if len(r) >= 2]
    result = correlate_hrv_kp(pairs)
    return asdict(result) if result else {"error": "Insufficient data (need >= 3 readings)"}


# --- Group Sessions ---
group_router = APIRouter(prefix="/api/v1/sessions/group", tags=["group_sessions"])
_group_mgr: GroupSessionManager | None = None


class CreateRoomRequest(BaseModel):
    host_user_id: str
    protocol_id: str | None = None
    max_participants: int = Field(default=10, ge=2, le=100)


class JoinRoomRequest(BaseModel):
    user_id: str
    display_name: str


@group_router.post("/rooms")
async def create_room(req: CreateRoomRequest) -> dict[str, Any]:
    room = _get_group_mgr().create_room(req.host_user_id, req.protocol_id, req.max_participants)
    return asdict(room)


@group_router.post("/rooms/{room_id}/join")
async def join_room(room_id: str, req: JoinRoomRequest) -> dict[str, Any]:
    ok = _get_group_mgr().join_room(room_id, req.user_id, req.display_name)
    return {"joined": ok}


@group_router.post("/rooms/{room_id}/start")
async def start_room(room_id: str, host_user_id: str) -> dict[str, Any]:
    return {"started": _get_group_mgr().start_room(room_id, host_user_id)}


@group_router.post("/rooms/{room_id}/end")
async def end_room(room_id: str) -> dict[str, Any]:
    room = _get_group_mgr().end_room(room_id)
    return asdict(room) if room else {"error": "Room not found"}


@group_router.get("/rooms/{room_id}")
async def get_room(room_id: str) -> dict[str, Any]:
    room = _get_group_mgr().get_room(room_id)
    return asdict(room) if room else {"error": "Room not found"}


@group_router.get("/rooms/{room_id}/evs")
async def group_evs(room_id: str) -> dict[str, Any]:
    avg = _get_group_mgr().group_evs_avg(room_id)
    return {"evs_avg": avg}


# --- Educational ---
edu_router = APIRouter(prefix="/api/v1/education", tags=["education"])
_edu: EducationalEngine | None = None


@edu_router.get("/lessons")
async def list_lessons(
    category: str | None = None, difficulty: str | None = None
) -> list[dict[str, Any]]:
    return [asdict(ls) for ls in _get_edu().list_lessons(category, difficulty)]


@edu_router.get("/lessons/{lesson_id}")
async def get_lesson(lesson_id: str) -> dict[str, Any]:
    ls = _get_edu().get_lesson(lesson_id)
    return asdict(ls) if ls else {"error": "Not found"}


@edu_router.post("/lessons/{lesson_id}/complete")
async def complete_lesson(
    lesson_id: str, user_id: str, quiz_score: float | None = None
) -> dict[str, Any]:
    progress = _get_edu().complete_lesson(user_id, lesson_id, quiz_score)
    return asdict(progress)


@edu_router.get("/progress/{user_id}")
async def get_progress(user_id: str) -> dict[str, Any]:
    edu = _get_edu()
    return {
        "progress": [asdict(p) for p in edu.get_progress(user_id)],
        "completion_pct": edu.completion_pct(user_id),
    }


@edu_router.get("/next/{user_id}")
async def next_lesson(user_id: str) -> dict[str, Any]:
    ls = _get_edu().next_lesson(user_id)
    return asdict(ls) if ls else {"message": "All lessons completed"}


# --- Knowledge Base ---
kb_router = APIRouter(prefix="/api/v1/knowledge", tags=["knowledge"])
_kb: KnowledgeBase | None = None


@kb_router.get("/search")
async def kb_search(q: str, category: str | None = None, limit: int = 10) -> list[dict[str, Any]]:
    return [asdict(e) for e in _get_kb().search(q, category, limit)]


@kb_router.get("/categories")
async def kb_categories() -> list[str]:
    return _get_kb().list_categories()


@kb_router.get("/{entry_id}")
async def kb_get(entry_id: str) -> dict[str, Any]:
    entry = _get_kb().get(entry_id)
    return asdict(entry) if entry else {"error": "Not found"}


# --- Brain Coach ---
coach_router = APIRouter(prefix="/api/v1/coach", tags=["coach"])
_coach: BrainCoach | None = None


class CoachStartRequest(BaseModel):
    user_id: str
    style: str = "supportive"


class CoachMessageRequest(BaseModel):
    text: str


class DebriefRequest(BaseModel):
    evs_avg: float
    evs_peak: float
    evs_grade: str
    duration_min: float
    protocol_id: str


@coach_router.post("/start")
async def coach_start(req: CoachStartRequest) -> dict[str, Any]:
    from fluctara.intelligence.coach import CoachingStyle

    style = CoachingStyle(req.style)
    session = _get_coach().start_session(req.user_id, style)
    return {
        "session_id": session.session_id,
        "greeting": session.messages[0].text,
    }


@coach_router.post("/{session_id}/message")
async def coach_message(session_id: str, req: CoachMessageRequest) -> dict[str, Any]:
    msg = _get_coach().process_message(session_id, req.text)
    return {"response": msg.text} if msg else {"error": "Session not found"}


@coach_router.post("/{session_id}/debrief")
async def coach_debrief(session_id: str, req: DebriefRequest) -> dict[str, Any]:
    debrief = _get_coach().generate_debrief(
        session_id,
        req.evs_avg,
        req.evs_peak,
        req.evs_grade,
        req.duration_min,
        req.protocol_id,
    )
    return asdict(debrief)


# --- CGM Reports ---
cgm_router = APIRouter(prefix="/api/v1/cgm", tags=["cgm"])
_cgm: CGMReportEngine | None = None


class CGMReadingsRequest(BaseModel):
    readings: list[dict[str, Any]]


@cgm_router.post("/summary")
async def cgm_summary(req: CGMReadingsRequest) -> dict[str, Any]:
    from fluctara.devices.metabolic.cgm_reports import GlucoseReading

    readings = [
        GlucoseReading(r["value_mg_dl"], r.get("timestamp", ""), r.get("device", "unknown"))
        for r in req.readings
    ]
    summary = _get_cgm().summarize(readings)
    return asdict(summary) if summary else {"error": "No readings"}


@cgm_router.post("/hourly")
async def cgm_hourly(req: CGMReadingsRequest) -> dict[str, Any]:
    from fluctara.devices.metabolic.cgm_reports import GlucoseReading

    readings = [
        GlucoseReading(r["value_mg_dl"], r.get("timestamp", ""), r.get("device", "unknown"))
        for r in req.readings
    ]
    return _get_cgm().hourly_profile(readings)


@cgm_router.post("/export/csv")
async def cgm_csv(req: CGMReadingsRequest) -> Any:
    from fastapi.responses import PlainTextResponse

    from fluctara.devices.metabolic.cgm_reports import GlucoseReading

    readings = [
        GlucoseReading(r["value_mg_dl"], r.get("timestamp", ""), r.get("device", "unknown"))
        for r in req.readings
    ]
    return PlainTextResponse(_get_cgm().export_csv(readings), media_type="text/csv")
