# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for protocol intelligence and recommendations."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from fluctara.clinical.outcomes import OutcomeTracker
from fluctara.intelligence.recommender import ProtocolRecommender

router = APIRouter(prefix="/api/v1/intelligence", tags=["intelligence"])

_tracker: OutcomeTracker | None = None
_recommender: ProtocolRecommender | None = None


def _lazy_tracker() -> OutcomeTracker:
    global _tracker
    if _tracker is None:
        _tracker = OutcomeTracker()
    return _tracker


def _lazy_recommender() -> ProtocolRecommender:
    global _recommender
    if _recommender is None:
        _recommender = ProtocolRecommender()
    return _recommender


@router.get("/recommend")
def get_recommendations(limit: int = 5):
    tracker = _lazy_tracker()
    recommender = _lazy_recommender()
    outcomes = tracker.list_recent(limit)
    return {"recommendations": recommender.recommend(outcomes)}


@router.get("/insights/{session_id}")
def get_insights(session_id: str):
    tracker = _lazy_tracker()
    outcome = tracker.get(session_id)
    if outcome is None:
        raise HTTPException(404, "Session not found") from None
    recommender = _lazy_recommender()
    return recommender.session_insights(outcome)
