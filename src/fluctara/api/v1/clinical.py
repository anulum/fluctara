# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical
"""REST endpoints for clinical outcome tracking.

Authorisation
-------------
A recorded outcome carries a person's sensitive clinical data — their EVS
grade, HRV metrics and band powers from a protocol session — so it is
private to the authenticated user who recorded it. ``record`` binds the
owner from the verified token; the outcome list and the compliance
summary are scoped to the caller, and reading an outcome's FHIR
observation by id resolves through the owner, so a foreign or missing
session id is refused byte-identically (constant 404, no existence
oracle).
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import ListLimit, get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.clinical.fhir import session_to_observation
from fluctara.clinical.outcomes import OutcomeTracker

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

router = APIRouter(prefix="/api/v1/clinical", tags=["clinical"])

_tracker_lock = threading.RLock()
_tracker: OutcomeTracker | None = None


def _lazy_tracker() -> OutcomeTracker:
    """Return the outcome store, kept beside the ORM database like the intelligence routes'.

    It used to open a process-local in-memory database, so recorded outcomes vanished on
    every restart and the intelligence routes, which read ``outcomes.db``, never saw them.
    A tracker another module closed (the clinical and intelligence routes have been
    pointed at one shared object) is not reused: the next caller opens a new store.
    """
    global _tracker
    with _tracker_lock:
        if _tracker is not None and _tracker.is_closed():
            _tracker = None
        if _tracker is None:
            from fluctara.config import sibling_db_path

            _tracker = OutcomeTracker(sibling_db_path("outcomes.db"))
        return _tracker


def existing_outcome_tracker() -> OutcomeTracker | None:
    """Return the live or file-backed outcome store when outcomes can exist.

    ``None`` when no open tracker was made and ``outcomes.db`` does not exist, so a rights
    job does not create an empty database. A closed tracker counts as absent.
    """
    from pathlib import Path

    from fluctara.config import sibling_db_path

    global _tracker
    with _tracker_lock:
        if _tracker is not None and _tracker.is_closed():
            _tracker = None
        if _tracker is None and not Path(sibling_db_path("outcomes.db")).is_file():
            return None
        return _lazy_tracker()


def reset_outcome_tracker() -> None:
    """Close and drop the process's outcome tracker, for isolated app and test lifecycles."""
    global _tracker
    with _tracker_lock:
        if _tracker is not None:
            _tracker.close()
        _tracker = None


class RecordRequest(BaseModel):
    """Validated session outcome payload for clinical recording."""

    model_config = ConfigDict(allow_inf_nan=False)
    protocol_id: str
    duration_s: float = Field(..., gt=0)
    evs_grade: str = "F"
    evs_avg: float = 0.0
    evs_peak: float = 0.0
    band_powers_avg: dict[str, Any] = Field(default_factory=dict)
    hrv_metrics: dict[str, Any] | None = None
    adaptation_count: int = 0


#: Request fields that carry a reading or a score computed from EEG.
_READING_FIELDS = frozenset({"evs_grade", "evs_avg", "evs_peak", "band_powers_avg", "hrv_metrics"})


def forget_outcome_readings(user_id: str, db: Session) -> int:
    """Reset the readings of ``user_id``'s recorded outcomes; returns how many changed.

    The outcome store is a file beside the ORM database, so ``db`` is not needed. When no
    store exists there is nothing to reset, and none is created (since 2026-11-24).
    """
    del db
    tracker = existing_outcome_tracker()
    return 0 if tracker is None else tracker.forget_biometrics(user_id)


@router.post("/record")
def record_outcome(req: RecordRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Record the caller's session outcome; readings or EVS values need the biometric choice."""
    if req.model_fields_set & _READING_FIELDS:
        require_biometric_choice(user_id)
    tracker = _lazy_tracker()
    outcome = tracker.record(
        protocol_id=req.protocol_id,
        duration_s=req.duration_s,
        evs_grade=req.evs_grade,
        evs_avg=req.evs_avg,
        evs_peak=req.evs_peak,
        band_powers_avg=req.band_powers_avg,
        hrv_metrics=req.hrv_metrics,
        adaptation_count=req.adaptation_count,
        user_id=user_id,
    )
    return tracker.to_dict(outcome)


@router.get("/outcomes")
def list_outcomes(limit: ListLimit = 20, user_id: str = Depends(get_current_user_id)) -> Any:
    """Return the caller's most recent clinical outcomes, up to ``limit`` (1–200)."""
    tracker = _lazy_tracker()
    return {"outcomes": [tracker.to_dict(o) for o in tracker.list_recent(limit, user_id=user_id)]}


@router.get("/compliance")
def get_compliance(user_id: str = Depends(get_current_user_id)) -> Any:
    """Return the caller's clinical protocol compliance summary."""
    return _lazy_tracker().compliance_summary(user_id=user_id)


@router.get("/fhir/{session_id}")
def get_fhir(session_id: str, user_id: str = Depends(get_current_user_id)) -> Any:
    """Return one owner-scoped clinical outcome as a FHIR Observation resource."""
    tracker = _lazy_tracker()
    outcome = tracker.get(session_id, user_id=user_id)
    if outcome is None:
        raise HTTPException(404, "Session not found") from None
    return session_to_observation(outcome)
