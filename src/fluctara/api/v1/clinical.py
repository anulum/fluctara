# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for clinical outcome tracking."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fluctara.clinical.fhir import session_to_observation
from fluctara.clinical.outcomes import OutcomeTracker

router = APIRouter(prefix="/api/v1/clinical", tags=["clinical"])

_tracker: OutcomeTracker | None = None


def _lazy_tracker() -> OutcomeTracker:
    global _tracker
    if _tracker is None:
        _tracker = OutcomeTracker()
    return _tracker


class RecordRequest(BaseModel):
    protocol_id: str
    duration_s: float = Field(..., gt=0)
    evs_grade: str = "F"
    evs_avg: float = 0.0
    evs_peak: float = 0.0
    band_powers_avg: dict[str, Any] = Field(default_factory=dict)
    hrv_metrics: dict[str, Any] | None = None
    adaptation_count: int = 0


@router.post("/record")
def record_outcome(req: RecordRequest) -> Any:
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
    )
    return tracker.to_dict(outcome)


@router.get("/outcomes")
def list_outcomes(limit: int = 20) -> Any:
    tracker = _lazy_tracker()
    return {"outcomes": [tracker.to_dict(o) for o in tracker.list_recent(limit)]}


@router.get("/compliance")
def get_compliance() -> Any:
    return _lazy_tracker().compliance_summary()


@router.get("/fhir/{session_id}")
def get_fhir(session_id: str) -> Any:
    tracker = _lazy_tracker()
    outcome = tracker.get(session_id)
    if outcome is None:
        raise HTTPException(404, "Session not found") from None
    return session_to_observation(outcome)
