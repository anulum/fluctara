# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Intelligence
"""REST endpoints for protocol intelligence, optimization, and monitoring."""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id

if TYPE_CHECKING:
    from fluctara.clinical.outcomes import OutcomeTracker
    from fluctara.intelligence.monitor import ContinuousMonitor
    from fluctara.intelligence.optimizer import ProtocolOptimizer
    from fluctara.intelligence.recommender import ProtocolRecommender

router = APIRouter(prefix="/api/v1/intelligence", tags=["intelligence"])

_tracker: OutcomeTracker | None = None
_recommender: ProtocolRecommender | None = None
_optimizer: ProtocolOptimizer | None = None
_monitor: ContinuousMonitor | None = None


def _lazy_tracker() -> OutcomeTracker:
    global _tracker
    if _tracker is None:
        from fluctara.clinical.outcomes import OutcomeTracker

        _tracker = OutcomeTracker()
    return _tracker


def _lazy_recommender() -> ProtocolRecommender:
    global _recommender
    if _recommender is None:
        from fluctara.intelligence.recommender import ProtocolRecommender

        _recommender = ProtocolRecommender()
    return _recommender


def _lazy_optimizer() -> ProtocolOptimizer:
    global _optimizer
    if _optimizer is None:
        from fluctara.intelligence.optimizer import ProtocolOptimizer

        _optimizer = ProtocolOptimizer()
    return _optimizer


def _lazy_monitor() -> ContinuousMonitor:
    global _monitor
    if _monitor is None:
        from fluctara.intelligence.monitor import ContinuousMonitor

        _monitor = ContinuousMonitor()
    return _monitor


# --- Recommendations ---


@router.get("/recommend")
def get_recommendations(limit: int = 5) -> Any:
    tracker = _lazy_tracker()
    recommender = _lazy_recommender()
    outcomes = tracker.list_recent(limit)
    return {"recommendations": recommender.recommend(outcomes)}


@router.get("/insights/{session_id}")
def get_insights(session_id: str) -> Any:
    tracker = _lazy_tracker()
    outcome = tracker.get(session_id)
    if outcome is None:
        raise HTTPException(404, "Session not found") from None
    recommender = _lazy_recommender()
    return recommender.session_insights(outcome)


# --- Optimizer ---


class OptimizeRequest(BaseModel):
    goal: str = "maximize_entrainment"


class OutcomeRequest(BaseModel):
    goal: str = "maximize_entrainment"
    params: dict[str, Any]
    reward: float = Field(ge=0)
    biometric_state: list[float] | None = None


class AdaptRequest(BaseModel):
    biometric_state: list[float]


@router.post("/optimize")
def optimize(
    req: OptimizeRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    from fluctara.intelligence.optimizer import OptimizationGoal

    goal = OptimizationGoal(req.goal)
    result = _lazy_optimizer().optimize(user_id, goal)
    return asdict(result)


@router.post("/optimize/adapt")
def adapt_realtime(req: AdaptRequest) -> Any:
    import numpy as np

    action = _lazy_optimizer().adapt_realtime(np.array(req.biometric_state))
    return {"action": action}


@router.post("/optimize/outcome")
def record_outcome(
    req: OutcomeRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    import numpy as np

    from fluctara.intelligence.optimizer import OptimizationGoal

    goal = OptimizationGoal(req.goal)
    state = np.array(req.biometric_state) if req.biometric_state else None
    _lazy_optimizer().record_outcome(user_id, goal, req.params, req.reward, state)
    return {"status": "ok"}


# --- Effectiveness ---


class EffectivenessRequest(BaseModel):
    baseline: dict[str, Any] = {}
    measurements: dict[str, Any] = {}
    goal: str | None = "relaxation"


@router.post("/effectiveness")
def effectiveness(req: EffectivenessRequest) -> Any:
    from fluctara.intelligence.effectiveness import (
        BiometricBaseline,
        SessionMeasurements,
        score_session,
    )

    baseline = BiometricBaseline(
        **{k: v for k, v in req.baseline.items() if hasattr(BiometricBaseline, k)}
    )
    meas = SessionMeasurements(
        **{k: v for k, v in req.measurements.items() if hasattr(SessionMeasurements, k)}
    )
    result = score_session(baseline, meas, req.goal)
    return asdict(result)


# --- Continuous Monitor ---


class MonitorSampleRequest(BaseModel):
    session_id: str
    heart_rate: float = 0.0
    hrv_sdnn: float = 0.0
    hrv_rmssd: float = 0.0
    stress_level: float = 0.0
    coherence: float = 0.0
    source: str = "api"


@router.post("/monitor/start")
def monitor_start(user_id: str = Depends(get_current_user_id)) -> Any:
    session = _lazy_monitor().start_session(user_id)
    return {"status": "started", "session_id": session.session_id}


@router.post("/monitor/sample")
def monitor_sample(req: MonitorSampleRequest) -> Any:
    import time

    from fluctara.intelligence.monitor import BiometricSample

    sample = BiometricSample(
        timestamp=time.time(),
        source=req.source,
        heart_rate=req.heart_rate,
        hrv_sdnn=req.hrv_sdnn,
        hrv_rmssd=req.hrv_rmssd,
        stress_level=req.stress_level,
        coherence=req.coherence,
    )
    alerts = _lazy_monitor().add_sample(req.session_id, sample)
    return {"alerts": [asdict(a) for a in alerts]}


@router.get("/monitor/trends/{session_id}")
def monitor_trends(session_id: str) -> Any:
    trends = _lazy_monitor().get_trends(session_id)
    return {"trends": [asdict(t) for t in trends]}


@router.get("/monitor/state/{session_id}")
def monitor_state(session_id: str) -> Any:
    return _lazy_monitor().get_state(session_id)


@router.post("/monitor/stop/{session_id}")
def monitor_stop(session_id: str) -> Any:
    return _lazy_monitor().stop_session(session_id)
