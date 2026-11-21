# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Chakra Assessment Session
"""Compatibility routes for chakra assessment session analytics.

Each session is stamped with its creator's account id at ``/start`` (a
client-supplied ``user_id`` query is ignored — the token identity wins).
Every subsequent route resolves the session through ``_get_owned_session``,
which returns 404 unless the caller owns it, so one account can neither read
another's session (notes, outcomes, ratings, biofeedback logs) nor end,
overwrite or append logs to it. A foreign session id is indistinguishable
from a missing one (no existence oracle).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from fluctara.api.v1.deps import get_current_user_id

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

router = APIRouter(prefix="/api/v1/analytics/session", tags=["analytics", "chakra"])


@dataclass(slots=True)
class ChakraAssessmentSession:
    session_id: str
    user_id: str
    preset_id: str | None
    goal: str | None
    started_at: str
    ended_at: str | None = None
    rating: int | None = None
    notes: str = ""
    outcomes: str = ""
    logs: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "user_id": self.user_id,
            "preset_id": self.preset_id,
            "goal": self.goal,
            "started_at": self.started_at,
            "ended_at": self.ended_at,
            "rating": self.rating,
            "notes": self.notes,
            "outcomes": self.outcomes,
            "logs": list(self.logs),
        }


_SESSIONS: dict[str, ChakraAssessmentSession] = {}


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _get_owned_session(session_id: str, user_id: str) -> ChakraAssessmentSession:
    session = _SESSIONS.get(session_id)
    if session is None or session.user_id != user_id:
        # A session owned by another account is indistinguishable from a
        # missing one, so a foreign caller cannot probe for its existence.
        raise HTTPException(status_code=404, detail="session not found")
    return session


def forget_biofeedback_logs(user_id: str, db: Session) -> int:
    """Drop the biofeedback logs of ``user_id``'s sessions; returns how many went.

    They carry the HRV coherence reading. Other logs and the sessions stay; everything lives
    in process memory, so ``db`` is not needed.
    """
    del db
    dropped = 0
    for session in _SESSIONS.values():
        if session.user_id != user_id:
            continue
        kept = [log for log in session.logs if log.get("kind") != "biofeedback"]
        dropped += len(session.logs) - len(kept)
        session.logs[:] = kept
    return dropped


def _create_log(
    session_id: str, user_id: str, kind: str, payload: dict[str, Any]
) -> dict[str, Any]:
    session = _get_owned_session(session_id, user_id)
    record = {"kind": kind, "timestamp": _now(), **payload}
    session.logs.append(record)
    return {"status": "ok", "session_id": session_id, "log": record}


@router.post("/start")
def start_session(
    user_id: str = Depends(get_current_user_id),
    preset_id: str | None = None,
    goal: str | None = None,
) -> dict[str, Any]:
    session = ChakraAssessmentSession(
        session_id=uuid.uuid4().hex[:16],
        user_id=user_id,
        preset_id=preset_id,
        goal=goal,
        started_at=_now(),
    )
    _SESSIONS[session.session_id] = session
    return {"status": "ok", "session": session.as_dict()}


@router.get("/{session_id}")
def get_session(session_id: str, user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    session = _get_owned_session(session_id, user_id)
    return {"status": "ok", "session": session.as_dict()}


@router.post("/{session_id}/end")
def end_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    rating: int | None = None,
    notes: str = "",
    outcomes: str = "",
) -> dict[str, Any]:
    session = _get_owned_session(session_id, user_id)
    session.ended_at = _now()
    session.rating = rating
    session.notes = notes
    session.outcomes = outcomes
    return {"status": "ok", "session": session.as_dict()}


@router.post("/{session_id}/log/frequency")
def log_frequency(
    session_id: str,
    carrier_freq: float,
    beat_freq: float,
    duration_secs: float = 0,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    return _create_log(
        session_id,
        user_id,
        "frequency",
        {
            "carrier_freq": carrier_freq,
            "beat_freq": beat_freq,
            "duration_secs": duration_secs,
        },
    )


@router.post("/{session_id}/log/chakra")
def log_chakra(
    session_id: str,
    chakra_num: int,
    duration_secs: float = 0,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    return _create_log(
        session_id,
        user_id,
        "chakra",
        {
            "chakra_num": chakra_num,
            "duration_secs": duration_secs,
        },
    )


@router.post("/{session_id}/log/scpn")
def log_scpn(
    session_id: str, layers: str, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    parsed_layers = [int(layer.strip()) for layer in layers.split(",") if layer.strip()]
    return _create_log(session_id, user_id, "scpn", {"layers": parsed_layers})


def _require_biometric_choice(user_id: str) -> None:
    """Refuse a biofeedback reading without the explicit biometric choice.

    The privacy stack loads on the first gated request, so importing this module stays light.
    """
    from fluctara.api.v1.privacy import require_biometric_choice

    require_biometric_choice(user_id)


class BiofeedbackLogRequest(BaseModel):
    """A biofeedback reading, sent in the body so it never appears in a URL or its logs."""

    model_config = ConfigDict(allow_inf_nan=False)

    hrv_coherence: float
    brain_state: str = "unknown"
    arousal: float = 0.5


@router.post("/{session_id}/log/biofeedback")
def log_biofeedback(
    session_id: str,
    req: BiofeedbackLogRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Log the caller's HRV coherence and state; the reading needs the biometric choice."""
    _require_biometric_choice(user_id)
    return _create_log(
        session_id,
        user_id,
        "biofeedback",
        {
            "hrv_coherence": req.hrv_coherence,
            "brain_state": req.brain_state,
            "arousal": req.arousal,
        },
    )
