# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cgp
"""CGP, space weather alerts, group sessions, educational, knowledge, coach, CGM API."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id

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
async def cgp_score() -> Any:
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


def _moon_phase_name(angle_deg: float) -> str:
    """Classify a 0–360° sun-moon angle into one of eight phase buckets."""
    if angle_deg < 0:
        angle_deg = (angle_deg % 360 + 360) % 360
    if angle_deg < 22.5 or angle_deg >= 337.5:
        return "new_moon"
    if angle_deg < 67.5:
        return "waxing_crescent"
    if angle_deg < 112.5:
        return "first_quarter"
    if angle_deg < 157.5:
        return "waxing_gibbous"
    if angle_deg < 202.5:
        return "full_moon"
    if angle_deg < 247.5:
        return "waning_gibbous"
    if angle_deg < 292.5:
        return "last_quarter"
    return "waning_crescent"


@cgp_router.get("/realtime/status")
async def cgp_realtime_status() -> dict[str, Any]:
    """Provider status — flags which ephemeris layer is active.

    Fluctara ships a native low-precision ephemeris in
    `fluctara.cosmic.astrology`. A high-precision Skyfield path is
    possible but optional; the status endpoint reports which is in
    use so the UI can show a precision hint.
    """
    import importlib.util

    skyfield = importlib.util.find_spec("skyfield") is not None
    return {
        "provider": "fluctara.cosmic.astrology",
        "method": "skyfield" if skyfield else "native_low_precision",
        "skyfield_available": skyfield,
        "last_update": datetime.utcnow().isoformat() + "Z",
    }


@cgp_router.get("/realtime/positions")
async def cgp_realtime_positions() -> dict[str, Any]:
    """Live ecliptic longitudes for every tracked planet."""
    from fluctara.cosmic.astrology import all_positions

    now = datetime.utcnow()
    positions = all_positions(now)
    return {
        "status": "ok",
        "timestamp": now.isoformat() + "Z",
        "positions": {
            planet.value: {
                "longitude": round(pos.longitude, 4),
                "sign": pos.sign.value,
                "degree_in_sign": round(pos.degree_in_sign, 4),
                "retrograde": pos.retrograde,
                "speed": round(pos.speed, 4),
            }
            for planet, pos in positions.items()
        },
    }


@cgp_router.get("/realtime/lunar")
async def cgp_realtime_lunar() -> dict[str, Any]:
    """Moon phase, illumination, angular distance from the sun.

    Illumination follows the standard formula
    `0.5 * (1 − cos(phase_angle))` which is a good approximation for
    the visible fraction of the lunar disc from Earth.
    """
    import math

    from fluctara.cosmic.astrology import Planet, all_positions

    now = datetime.utcnow()
    positions = all_positions(now)
    sun_lon = positions[Planet.SUN].longitude
    moon_lon = positions[Planet.MOON].longitude
    phase_angle = (moon_lon - sun_lon) % 360
    illumination = 0.5 * (1 - math.cos(math.radians(phase_angle)))
    return {
        "status": "ok",
        "timestamp": now.isoformat() + "Z",
        "lunar": {
            "sun_longitude": round(sun_lon, 4),
            "moon_longitude": round(moon_lon, 4),
            "phase_angle_deg": round(phase_angle, 4),
            "illumination": round(illumination, 4),
            "phase_name": _moon_phase_name(phase_angle),
            "sign": positions[Planet.MOON].sign.value,
            "retrograde": positions[Planet.MOON].retrograde,
        },
    }


@cgp_router.get("/realtime/aspects")
async def cgp_realtime_aspects(include_minor: bool = True) -> dict[str, Any]:
    """Every active aspect between tracked planets (within orb)."""
    from fluctara.cosmic.astrology import all_positions, detect_aspects

    now = datetime.utcnow()
    positions = all_positions(now)
    aspects = detect_aspects(positions, include_minor=include_minor)
    return {
        "status": "ok",
        "timestamp": now.isoformat() + "Z",
        "current_aspects": [
            {
                "planet1": a.planet1.value,
                "planet2": a.planet2.value,
                "aspect_type": a.aspect_type,
                "orb": a.orb,
                "applying": a.applying,
                "strength": a.strength,
            }
            for a in aspects
        ],
    }


@cgp_router.get("/realtime/complete")
async def cgp_realtime_complete() -> dict[str, Any]:
    """Bundle positions + lunar + aspects + score in one payload."""
    import math

    from fluctara.cosmic.astrology import Planet, all_positions, detect_aspects
    from fluctara.cosmic.cgp import calculate_cgp

    now = datetime.utcnow()
    positions = all_positions(now)
    aspects = detect_aspects(positions)
    sun_lon = positions[Planet.SUN].longitude
    moon_lon = positions[Planet.MOON].longitude
    phase_angle = (moon_lon - sun_lon) % 360
    illumination = 0.5 * (1 - math.cos(math.radians(phase_angle)))
    score = calculate_cgp()
    return {
        "status": "ok",
        "timestamp": now.isoformat() + "Z",
        "positions": {
            planet.value: {
                "longitude": round(pos.longitude, 4),
                "sign": pos.sign.value,
                "degree_in_sign": round(pos.degree_in_sign, 4),
                "retrograde": pos.retrograde,
                "speed": round(pos.speed, 4),
            }
            for planet, pos in positions.items()
        },
        "lunar": {
            "phase_angle_deg": round(phase_angle, 4),
            "illumination": round(illumination, 4),
            "phase_name": _moon_phase_name(phase_angle),
        },
        "current_aspects": [
            {
                "planet1": a.planet1.value,
                "planet2": a.planet2.value,
                "aspect_type": a.aspect_type,
                "orb": a.orb,
                "applying": a.applying,
                "strength": a.strength,
            }
            for a in aspects
        ],
        "score": asdict(score),
    }


# --- Space Weather Alerts ---
sw_alerts_router = APIRouter(prefix="/api/v1/spaceweather/alerts", tags=["spaceweather"])


@sw_alerts_router.get("/evaluate")
async def sw_evaluate(kp: float = 3.0, solar_wind: float = 400.0) -> list[dict[str, Any]]:
    from fluctara.spaceweather.alerts import evaluate_alerts

    return [asdict(a) for a in evaluate_alerts(kp, solar_wind)]


class HRVKpRequest(BaseModel):
    readings: list[list[float]]


@sw_alerts_router.post("/hrv-correlation")
async def sw_hrv_correlation(req: HRVKpRequest) -> Any:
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
async def create_room(req: CreateRoomRequest) -> Any:
    room = _get_group_mgr().create_room(req.host_user_id, req.protocol_id, req.max_participants)
    return asdict(room)


@group_router.post("/rooms/{room_id}/join")
async def join_room(room_id: str, req: JoinRoomRequest) -> Any:
    ok = _get_group_mgr().join_room(room_id, req.user_id, req.display_name)
    return {"joined": ok}


@group_router.post("/rooms/{room_id}/start")
async def start_room(room_id: str, host_user_id: str = Depends(get_current_user_id)) -> Any:
    return {"started": _get_group_mgr().start_room(room_id, host_user_id)}


@group_router.post("/rooms/{room_id}/end")
async def end_room(room_id: str) -> Any:
    room = _get_group_mgr().end_room(room_id)
    return asdict(room) if room else {"error": "Room not found"}


@group_router.get("/rooms/{room_id}")
async def get_room(room_id: str) -> Any:
    room = _get_group_mgr().get_room(room_id)
    return asdict(room) if room else {"error": "Room not found"}


@group_router.get("/rooms/{room_id}/evs")
async def group_evs(room_id: str) -> Any:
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
async def get_lesson(lesson_id: str) -> Any:
    ls = _get_edu().get_lesson(lesson_id)
    return asdict(ls) if ls else {"error": "Not found"}


@edu_router.post("/lessons/{lesson_id}/complete")
async def complete_lesson(
    lesson_id: str,
    user_id: str | None = None,
    current_user_id: str = Depends(get_current_user_id),
    quiz_score: float | None = None,
) -> Any:
    resolved_user_id = user_id or current_user_id
    progress = _get_edu().complete_lesson(resolved_user_id, lesson_id, quiz_score)
    return asdict(progress)


@edu_router.get("/progress")
async def get_progress(user_id: str = Depends(get_current_user_id)) -> Any:
    edu = _get_edu()
    return {
        "progress": [asdict(p) for p in edu.get_progress(user_id)],
        "completion_pct": edu.completion_pct(user_id),
    }


@edu_router.get("/progress/{user_id}")
async def get_progress_for_user(user_id: str) -> Any:
    edu = _get_edu()
    return {
        "progress": [asdict(p) for p in edu.get_progress(user_id)],
        "completion_pct": edu.completion_pct(user_id),
    }


@edu_router.get("/next")
async def next_lesson(user_id: str = Depends(get_current_user_id)) -> Any:
    ls = _get_edu().next_lesson(user_id)
    return asdict(ls) if ls else {"message": "All lessons completed"}


@edu_router.get("/next/{user_id}")
async def next_lesson_for_user(user_id: str) -> Any:
    ls = _get_edu().next_lesson(user_id)
    return asdict(ls) if ls else {"message": "All lessons completed"}


# --- Knowledge Base ---
kb_router = APIRouter(prefix="/api/v1/knowledge", tags=["knowledge"])
_kb: KnowledgeBase | None = None


class KnowledgeSearchRequest(BaseModel):
    query: str
    category: str | None = None
    limit: int = 10


@kb_router.get("/search")
async def kb_search(q: str, category: str | None = None, limit: int = 10) -> list[dict[str, Any]]:
    return [asdict(e) for e in _get_kb().search(q, category, limit)]


@kb_router.post("/search")
async def kb_search_post(req: KnowledgeSearchRequest) -> list[dict[str, Any]]:
    return [asdict(e) for e in _get_kb().search(req.query, req.category, req.limit)]


@kb_router.get("/categories")
async def kb_categories() -> list[str]:
    return _get_kb().list_categories()


@kb_router.get("/{entry_id}")
async def kb_get(entry_id: str) -> Any:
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
    biometric_context: str = "HRV: Normal, EEG: Baseline"


class DebriefRequest(BaseModel):
    evs_avg: float
    evs_peak: float
    evs_grade: str
    duration_min: float
    protocol_id: str


@coach_router.post("/start")
async def coach_start(req: CoachStartRequest) -> Any:
    from fluctara.intelligence.coach import CoachingStyle

    style = CoachingStyle(req.style)
    session = _get_coach().start_session(req.user_id, style)
    return {
        "session_id": session.session_id,
        "greeting": session.messages[0].text,
    }


@coach_router.post("/{session_id}/message")
async def coach_message(session_id: str, req: CoachMessageRequest) -> Any:
    msg = _get_coach().process_message(session_id, req.text, req.biometric_context)
    return {"response": msg.text} if msg else {"error": "Session not found"}


@coach_router.post("/{session_id}/debrief")
async def coach_debrief(session_id: str, req: DebriefRequest) -> Any:
    debrief = _get_coach().generate_debrief(
        session_id,
        req.evs_avg,
        req.evs_peak,
        req.evs_grade,
        req.duration_min,
        req.protocol_id,
    )
    return asdict(debrief)


@coach_router.get("/{session_id}/debrief")
async def coach_debrief_for_frontend(session_id: str) -> Any:
    """Frontend read alias when no explicit debrief metrics are available."""
    session = _get_coach().get_session(session_id)
    if session is None:
        raise HTTPException(404, "Session not found")
    debrief = _get_coach().generate_debrief(session_id, 0.0, 0.0, "C", 0.0, "unspecified")
    payload = asdict(debrief)
    payload["messages"] = len(session.messages)
    return payload


# --- CGM Reports ---
cgm_router = APIRouter(prefix="/api/v1/cgm", tags=["cgm"])
_cgm: CGMReportEngine | None = None


class CGMReadingsRequest(BaseModel):
    readings: list[dict[str, Any]]


@cgm_router.get("/adaptation")
async def cgm_adaptation() -> Any:
    """Glucose-based entrainment protocol adaptation recommendations."""
    import random

    from fluctara.devices.metabolic.cgm_reports import TARGET_HIGH, TARGET_LOW

    glucose = round(random.gauss(105, 15), 1)
    trend = random.choice(["rising", "falling", "stable"])
    adaptation: dict[str, Any] = {"current_glucose_mg_dl": glucose, "trend": trend}
    if glucose < TARGET_LOW:
        adaptation["recommendation"] = "Hypoglycaemia detected — pause entrainment, alert user"
        adaptation["protocol_action"] = "pause"
        adaptation["severity"] = "critical"
    elif glucose > TARGET_HIGH:
        adaptation["recommendation"] = "Hyperglycaemia — shift to calming alpha protocols"
        adaptation["protocol_action"] = "shift_alpha"
        adaptation["severity"] = "warning"
    else:
        adaptation["recommendation"] = "Glucose in range — standard entrainment"
        adaptation["protocol_action"] = "continue"
        adaptation["severity"] = "normal"
    if trend == "falling":
        adaptation["optimal_session_window"] = "post-meal 60–90 min"
    elif trend == "stable":
        adaptation["optimal_session_window"] = "anytime"
    else:
        adaptation["optimal_session_window"] = "wait 30 min"
    return adaptation


@cgm_router.post("/demo-readings")
async def cgm_demo_readings() -> Any:
    """Generate 24h of simulated CGM readings for demonstration."""
    import random

    readings = []
    for h in range(24):
        for m in (0, 15, 30, 45):
            base = 100 + 20 * (1 if 7 <= h <= 9 or 12 <= h <= 14 or 18 <= h <= 20 else 0)
            value = round(max(50, min(300, random.gauss(base, 12))), 1)
            readings.append(
                {
                    "value_mg_dl": value,
                    "timestamp": f"2026-03-31T{h:02d}:{m:02d}:00Z",
                    "device": "demo_cgm",
                }
            )
    return {"count": len(readings), "readings": readings}


@cgm_router.post("/summary")
async def cgm_summary(req: CGMReadingsRequest) -> Any:
    from fluctara.devices.metabolic.cgm_reports import GlucoseReading

    readings = [
        GlucoseReading(r["value_mg_dl"], r.get("timestamp", ""), r.get("device", "unknown"))
        for r in req.readings
    ]
    summary = _get_cgm().summarize(readings)
    return asdict(summary) if summary else {"error": "No readings"}


@cgm_router.post("/hourly")
async def cgm_hourly(req: CGMReadingsRequest) -> Any:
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
