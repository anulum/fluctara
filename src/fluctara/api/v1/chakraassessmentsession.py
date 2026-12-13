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
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from threading import Lock, RLock
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session

router = APIRouter(prefix="/api/v1/analytics/session", tags=["analytics", "chakra"])


@dataclass(slots=True)
class ChakraAssessmentSession:
    """An account-owned assessment with an ordered log and a single final result."""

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

    lock: RLock = field(default_factory=RLock, init=False, repr=False, compare=False)

    def as_dict(self) -> dict[str, Any]:
        """Capture the result and log list together, including after closure."""
        with self.lock:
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


_REGISTRY_LOCK = Lock()
_SESSIONS: dict[str, ChakraAssessmentSession] = {}


def _now() -> str:
    """Return the current UTC instant as an ISO timestamp."""
    return datetime.now(UTC).isoformat()


def _get_owned_session(session_id: str, user_id: str) -> ChakraAssessmentSession:
    """Resolve a session without disclosing its existence to other accounts."""
    with _REGISTRY_LOCK:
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
    with _REGISTRY_LOCK:
        sessions = tuple(_SESSIONS.values())
    for session in sessions:
        if session.user_id != user_id:
            continue
        with session.lock:
            kept = [log for log in session.logs if log.get("kind") != "biofeedback"]
            dropped += len(session.logs) - len(kept)
            session.logs[:] = kept
    return dropped


def _require_open(session: ChakraAssessmentSession) -> None:
    """Reject late writes while holding the session lock."""
    if session.ended_at is not None:
        raise HTTPException(status_code=409, detail="session already ended")


def _create_log(
    session_id: str,
    user_id: str,
    kind: str,
    payload: dict[str, Any],
    *,
    authorize: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Append a validated entry to an open assessment owned by the caller."""
    session = _get_owned_session(session_id, user_id)
    with session.lock:
        _require_open(session)
        if authorize is not None:
            authorize(user_id)
        record = {"kind": kind, "timestamp": _now(), **payload}
        session.logs.append(record)
        return {"status": "ok", "session_id": session_id, "log": record}


@router.post("/start")
def start_session(
    user_id: str = Depends(get_current_user_id),
    preset_id: str | None = None,
    goal: str | None = None,
) -> dict[str, Any]:
    """Open an assessment for the signed-in account in this server process."""
    session = ChakraAssessmentSession(
        session_id=uuid.uuid4().hex[:16],
        user_id=user_id,
        preset_id=preset_id,
        goal=goal,
        started_at=_now(),
    )
    with _REGISTRY_LOCK:
        _SESSIONS[session.session_id] = session
    return {"status": "ok", "session": session.as_dict()}


@router.get("/{session_id}")
def get_session(session_id: str, user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return the caller’s current assessment snapshot, including retained logs."""
    session = _get_owned_session(session_id, user_id)
    return {"status": "ok", "session": session.as_dict()}


_CLOSED: dict[int | str, dict[str, Any]] = {409: {"description": "Session already ended"}}


@router.post("/{session_id}/end", responses=_CLOSED)
def end_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    rating: int | None = None,
    notes: str = "",
    outcomes: str = "",
) -> dict[str, Any]:
    """Finalize the caller’s assessment once. Further writes return 409."""
    session = _get_owned_session(session_id, user_id)
    with session.lock:
        _require_open(session)
        session.ended_at = _now()
        session.rating = rating
        session.notes = notes
        session.outcomes = outcomes
        return {"status": "ok", "session": session.as_dict()}


@router.post("/{session_id}/log/frequency", responses=_CLOSED)
def log_frequency(
    session_id: str,
    carrier_freq: Annotated[float, Query(gt=0, allow_inf_nan=False)],
    beat_freq: Annotated[float, Query(ge=0, allow_inf_nan=False)],
    duration_secs: Annotated[float, Query(ge=0, allow_inf_nan=False)] = 0,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Record finite carrier and beat frequencies and a nonnegative duration."""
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


@router.post("/{session_id}/log/chakra", responses=_CLOSED)
def log_chakra(
    session_id: str,
    chakra_num: Annotated[int, Query(ge=1, le=7)],
    duration_secs: Annotated[float, Query(ge=0, allow_inf_nan=False)] = 0,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Record a chakra number from 1 to 7 and the elapsed seconds."""
    return _create_log(
        session_id,
        user_id,
        "chakra",
        {
            "chakra_num": chakra_num,
            "duration_secs": duration_secs,
        },
    )


@router.post("/{session_id}/log/scpn", responses=_CLOSED)
def log_scpn(
    session_id: str, layers: str, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Record an ordered list of comma-separated layer numbers without empty entries."""
    try:
        parsed_layers = [int(layer.strip()) for layer in layers.split(",")]
    except ValueError as exc:
        raise HTTPException(422, "layers must be comma-separated integers") from exc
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

    hrv_coherence: float = Field(strict=True)
    brain_state: str = "unknown"
    arousal: float = Field(0.5, strict=True)


@router.post("/{session_id}/log/biofeedback", responses=_CLOSED)
def log_biofeedback(
    session_id: str,
    req: BiofeedbackLogRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Log the caller's HRV coherence and state; the reading needs the biometric choice."""
    return _create_log(
        session_id,
        user_id,
        "biofeedback",
        {
            "hrv_coherence": req.hrv_coherence,
            "brain_state": req.brain_state,
            "arousal": req.arousal,
        },
        authorize=_require_biometric_choice,
    )
