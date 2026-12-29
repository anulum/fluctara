# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Brain Coach
"""Conversational coaching endpoints.

Start sessions, exchange messages and generate debriefs.

Previously bundled in `cgp.py`.
Engine (`fluctara.intelligence.coach`) imports lazily inside
`_get_coach` — contract covered by
`tests/unit/test_startup.py::test_braincoach_defers_engine`.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.db.deps import Session, get_db
from fluctara.first_use import made_once

if TYPE_CHECKING:
    from fluctara.intelligence.coach import BrainCoach
    from fluctara.intelligence.coach_persistence import PersistedCoach
    from fluctara.intelligence.dose_persistence import DoseStore


coach_router = APIRouter(prefix="/api/v1/coach", tags=["coach"])
_coach: BrainCoach | None = None


@made_once
def _get_coach() -> BrainCoach:
    global _coach
    if _coach is None:
        from fluctara.intelligence.coach import BrainCoach

        _coach = BrainCoach()
    return _coach


def erase_user_data(user_id: str) -> int:
    """Remove the account's cached conversations without initialising the coach."""
    return _coach.erase_user(user_id) if _coach is not None else 0


def _persisted_coach(db: Session = Depends(get_db)) -> PersistedCoach:
    """Load the conversation store lazily for this request.

    Import persistence on demand to keep the database layer out of route imports.
    """
    from fluctara.intelligence.coach_persistence import PersistedCoach

    return PersistedCoach(_get_coach(), db)


def _dose_store(db: Session = Depends(get_db)) -> DoseStore:
    """Per-request dose-response store (import deferred like the coach store)."""
    from fluctara.intelligence.dose_persistence import DoseStore

    return DoseStore(db)


class CoachStartRequest(BaseModel):
    """Conversation style for a new coaching session."""

    style: str = "supportive"


class CoachMessageRequest(BaseModel):
    """Message text and biometric context for the coach."""

    text: str
    biometric_context: str = "HRV: Normal, EEG: Baseline"


class DebriefRequest(BaseModel):
    """Session measurements used to prepare a coaching debrief."""

    model_config = ConfigDict(allow_inf_nan=False)
    evs_avg: float
    evs_peak: float
    evs_grade: str
    duration_min: float
    protocol_id: str


@coach_router.post("/start")
def coach_start(
    req: CoachStartRequest,
    user_id: str = Depends(get_current_user_id),
    coach: PersistedCoach = Depends(_persisted_coach),
) -> Any:
    """Start a persisted coaching session for the authenticated caller."""
    from fluctara.intelligence.coach import CoachingStyle

    try:
        style = CoachingStyle(req.style)
    except ValueError as exc:
        valid = [s.value for s in CoachingStyle]
        raise HTTPException(
            status_code=422,
            detail=f"invalid style {req.style!r}; valid options: {valid}",
        ) from exc
    session = coach.start(user_id, style)
    return {
        "session_id": session.session_id,
        "greeting": session.messages[0].text,
    }


@coach_router.post("/{session_id}/message")
def coach_message(
    session_id: str,
    req: CoachMessageRequest,
    user_id: str = Depends(get_current_user_id),
    coach: PersistedCoach = Depends(_persisted_coach),
) -> Any:
    """Answer a coaching message; a sent biometric context needs the biometric choice.

    The context only shapes the reply and is not kept.
    """
    if "biometric_context" in req.model_fields_set:
        require_biometric_choice(user_id)
    msg = coach.message(session_id, req.text, req.biometric_context, owner=user_id)
    return {"response": msg.text} if msg else {"error": "Session not found"}


@coach_router.post("/{session_id}/debrief")
async def coach_debrief(
    session_id: str, req: DebriefRequest, user_id: str = Depends(get_current_user_id)
) -> Any:
    """Generate a debrief from the supplied session measurements."""
    # No owner gate: the debrief is computed purely from the caller's own request
    # metrics and echoes back the path session_id — it reads no stored session
    # state, so there is nothing another tenant's session could expose here.
    require_biometric_choice(user_id)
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
def coach_debrief_for_frontend(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    coach: PersistedCoach = Depends(_persisted_coach),
) -> Any:
    """Frontend read alias when no explicit debrief metrics are available."""
    session = coach.get_session(session_id, owner=user_id)
    if session is None:
        raise HTTPException(404, "Session not found")
    debrief = _get_coach().generate_debrief(session_id, 0.0, 0.0, "C", 0.0, "unspecified")
    payload = asdict(debrief)
    payload["messages"] = len(session.messages)
    return payload


@coach_router.get("/dose-response/guidance")
def coach_dose_response_guidance(
    user_id: str = Depends(get_current_user_id),
    store: DoseStore = Depends(_dose_store),
) -> Any:
    """Observed-pattern and population-prior projection explanations.

    Observed response changes remain non-causal. Fixed parameters and scheduling
    intervals remain uncalibrated population priors rather than personal fits.
    """
    return {
        "advisories": [
            {
                "kind": advisory.kind.value,
                "severity": advisory.severity.value,
                "basis": advisory.basis.value,
                "message": advisory.message,
                "evidence": dict(advisory.evidence),
                "claim_boundary": advisory.claim_boundary,
            }
            for advisory in store.guidance(user_id)
        ]
    }
