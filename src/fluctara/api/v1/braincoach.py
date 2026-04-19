# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Brain Coach
"""Brain-coach conversational endpoints.

Previously lived alongside CGP in `cgp.py`; split out so each file
owns a single responsibility (SHARED_CONTEXT rule 10).
"""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

if TYPE_CHECKING:
    from fluctara.intelligence.coach import BrainCoach


coach_router = APIRouter(prefix="/api/v1/coach", tags=["coach"])
_coach: BrainCoach | None = None


def _get_coach() -> BrainCoach:
    global _coach
    if _coach is None:
        from fluctara.intelligence.coach import BrainCoach

        _coach = BrainCoach()
    return _coach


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
