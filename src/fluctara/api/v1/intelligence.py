# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Intelligence
"""REST endpoints for protocol intelligence, optimisation and monitoring.

The global middleware authenticates every route. Only the signed-in caller
can access their outcome history or monitoring sessions. Unknown session ids
and sessions belonging to a different account produce the same response.
The monitor checks the current biometric choice before using readings and
again before returning them.

The optimiser routes use ``Depends(get_current_user_id)``. The adaptation
route reads only the caller's Q-table, which learns from the transitions
the caller submits to :func:`record_outcome`. The ``/effectiveness``
calculator is stateless.
"""

from __future__ import annotations

import math
from dataclasses import asdict, fields
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from fluctara.api.v1.deps import ListLimit, get_current_user_id
from fluctara.api.v1.monitor_access import monitor_access, prevent_monitor_storage
from fluctara.api.v1.privacy import (
    get_rights_store,
    require_biometric_choice,
    require_processing_allowed,
)
from fluctara.db.deps import Session, get_db
from fluctara.first_use import made_once
from fluctara.privacy.registry import ProcessingAction

if TYPE_CHECKING:
    from fluctara.clinical.outcomes import OutcomeTracker
    from fluctara.intelligence.monitor import ContinuousMonitor
    from fluctara.intelligence.optimizer import OptimizationGoal, ProtocolOptimizer
    from fluctara.intelligence.recommender import ProtocolRecommender

router = APIRouter(prefix="/api/v1/intelligence", tags=["intelligence"])

_GoalName = Literal[
    "maximize_entrainment",
    "maximize_coherence",
    "minimize_time",
    "deep_state",
    "quick_recovery",
]
_Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]

_tracker: OutcomeTracker | None = None
_recommender: ProtocolRecommender | None = None
_optimizer: ProtocolOptimizer | None = None
_monitor: ContinuousMonitor | None = None

# (user_id, goal) pairs whose persisted outcome history has already been replayed
# into the in-memory optimiser this process — guards against re-hydrating (which
# would double-count) on every request.
_hydrated: set[tuple[str, str]] = set()
# Withdrawal deletes every linked EVS row for an account. Track one exact row
# per learned profile so even withdrawal followed by re-grant invalidates it.
_session_rewards: dict[str, str] = {}


def _ensure_hydrated(
    optimizer: ProtocolOptimizer,
    goal: OptimizationGoal,
    user_id: str,
    db: Session,
) -> None:
    """Replay a user's persisted outcomes for this goal into the optimiser once.

    Makes the bandit durable across restarts: the first time a (user, goal) is
    touched in a process, its saved outcome history is fed back through
    ``record_outcome`` so the learned arm statistics are restored.
    """
    from fluctara.intelligence.persistence import (
        OptimizerOutcomeStore,
        is_session_reward,
        replay_rewards,
    )

    store = OptimizerOutcomeStore(db)
    linked = _session_rewards.get(user_id)
    if linked is not None and not store.still_present(user_id, linked):
        erase_user_data(user_id)
    key = (user_id, goal.value)
    if key in _hydrated:
        return
    for row_id, outcome in replay_rewards(db, user_id, goal.value):
        if is_session_reward(outcome, user_id):
            _session_rewards[user_id] = row_id
        params = outcome.get("params") or {}
        reward = float(outcome.get("reward", 0.0))
        optimizer.record_outcome(user_id, goal, params, reward)
    _hydrated.add(key)


@made_once
def _lazy_tracker() -> OutcomeTracker:
    """Return the process-wide outcome tracker, reopening it if its connection closed."""
    global _tracker
    # A closed connection left in the process singleton (for example the same
    # object the clinical routes closed) must not be handed to the next record.
    if _tracker is not None and _tracker.is_closed():
        _tracker = None
    if _tracker is None:
        from fluctara.clinical.outcomes import OutcomeTracker
        from fluctara.config import sibling_db_path

        # Persist outcomes beside the ORM database so /recommend and /insights
        # retain history across restarts (in-memory only in dev/test).
        _tracker = OutcomeTracker(sibling_db_path("outcomes.db"))
    return _tracker


@made_once
def _lazy_recommender() -> ProtocolRecommender:
    """Return the process-wide protocol recommender, importing it on first use."""
    global _recommender
    if _recommender is None:
        from fluctara.intelligence.recommender import ProtocolRecommender

        _recommender = ProtocolRecommender()
    return _recommender


@made_once
def _lazy_optimizer() -> ProtocolOptimizer:
    """Return the process-wide protocol optimiser, importing it on first use."""
    global _optimizer
    if _optimizer is None:
        from fluctara.intelligence.optimizer import ProtocolOptimizer

        _optimizer = ProtocolOptimizer()
    return _optimizer


@made_once
def _lazy_monitor() -> ContinuousMonitor:
    """Return the process-wide continuous monitor, importing it on first use."""
    global _monitor
    if _monitor is None:
        from fluctara.intelligence.monitor import ContinuousMonitor

        _monitor = ContinuousMonitor()
    return _monitor


def _require_biometric_choice(user_id: str) -> None:
    """Refuse processing of reported biometric states without the explicit biometric choice.

    Heart rate, heart-rate variability, stress and coherence samples and the states the
    optimiser learns from are biometric (see :func:`require_biometric_choice`).
    """
    require_biometric_choice(user_id)


def forget_biometric_state(user_id: str, db: Session) -> int:
    """Drop what this process learned or holds from ``user_id``'s biometric states.

    Clears the optimiser's Q-table and the monitoring sessions with their samples, without
    creating either service when it was never used, and returns how many items went. Both
    live in process memory, so ``db`` is not needed.
    """
    del db
    forgotten = 0
    if _optimizer is not None:
        forgotten += int(_optimizer.forget_biometric(user_id))
    if _monitor is not None:
        forgotten += _monitor.forget(user_id)
    return forgotten


def forget_session_optimizer(user_id: str) -> int:
    """Discard mixed learning only if this worker used a session reward.

    Direct rewards replay on the next request. Without a session link the
    profile belongs to ordinary account erasure, which counts it separately.
    """
    if user_id not in _session_rewards:
        return 0
    return erase_user_data(user_id)


def erase_user_data(user_id: str) -> int:
    """Clear the account's non-biometric optimiser caches and hydration markers."""
    _session_rewards.pop(user_id, None)
    keys = {key for key in _hydrated.copy() if key[0] == user_id}
    _hydrated.difference_update(keys)
    return len(keys) + (_optimizer.erase_user(user_id) if _optimizer is not None else 0)


# --- Recommendations ---


@router.get("/recommend")
def get_recommendations(
    limit: ListLimit = 5,
    user_id: str = Depends(get_current_user_id),
    *,
    projection_minutes: Annotated[
        float | None,
        Query(
            ge=5.0,
            le=60.0,
            description="Optional session duration in minutes for an uncalibrated score estimate.",
        ),
    ] = None,
) -> Any:
    """Rank protocols and optionally estimate supplied EVS without changing the order.

    The estimate uses the caller's scored sessions and needs active biometric
    and personalisation choices. Omit the duration to get the original list.
    """
    if projection_minutes is not None:
        rights = get_rights_store()
        require_processing_allowed(user_id, "PUR-BIOMETRIC", ProcessingAction.USE, rights)
        require_processing_allowed(user_id, "PUR-PERSONALISE", ProcessingAction.DERIVE, rights)

    outcomes = _lazy_tracker().list_recent(limit, user_id=user_id)
    ranked = _lazy_recommender().recommend(outcomes)
    if projection_minutes is not None:
        from fluctara.api.v1.sessions import get_store
        from fluctara.intelligence.session_projection import project_session_evs

        estimates = project_session_evs(
            get_store(),
            user_id,
            (row["protocol_id"] for row in ranked),
            duration_min=projection_minutes,
            limit=limit,
            instant=datetime.now(UTC),
        )
        for row in ranked:
            row["evs_projection"] = estimates[row["protocol_id"]]
    return {"recommendations": ranked}


@router.get("/insights/{session_id}")
def get_insights(session_id: str, user_id: str = Depends(get_current_user_id)) -> Any:
    """Strengths, improvements and next steps derived from one session's outcome."""
    tracker = _lazy_tracker()
    outcome = tracker.get(session_id, user_id=user_id)
    if outcome is None:
        raise HTTPException(404, "Session not found") from None
    recommender = _lazy_recommender()
    return recommender.session_insights(outcome)


# --- Optimizer ---


class OptimizeRequest(BaseModel):
    """Request body selecting an optimisation goal for the authenticated caller."""

    goal: _GoalName = "maximize_entrainment"


class OutcomeRequest(BaseModel):
    """Request body reporting a session reward and optional paired biometric transition."""

    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    goal: _GoalName = "maximize_entrainment"
    params: dict[_Label, float]
    reward: float = Field(ge=0.0)
    biometric_state: list[float] | None = Field(default=None, min_length=1)
    #: State after the session; with ``biometric_state`` it trains the caller's Q-table.
    next_biometric_state: list[float] | None = Field(default=None, min_length=1)

    @model_validator(mode="after")
    def _validate_state_pair(self) -> OutcomeRequest:
        """Require both pre- and post-session biometric states or neither."""
        if (self.biometric_state is None) != (self.next_biometric_state is None):
            raise ValueError("biometric_state and next_biometric_state must be supplied together")
        return self


class AdaptRequest(BaseModel):
    """Request body supplying the caller's current biometric state for real-time adaptation."""

    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    biometric_state: list[float] = Field(min_length=1)


@router.post("/optimize")
def optimize(
    req: OptimizeRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> Any:
    """Suggest protocol parameters from the user's UCB1 reward history.

    Use persisted outcomes and explore during a cold start until enough data is
    available.
    """
    from fluctara.intelligence.optimizer import OptimizationGoal

    goal = OptimizationGoal(req.goal)
    optimizer = _lazy_optimizer()
    _ensure_hydrated(optimizer, goal, user_id, db)
    result = optimizer.optimize(user_id, goal)
    return asdict(result)


@router.post("/optimize/adapt")
def adapt_realtime(req: AdaptRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Real-time parameter nudge from the caller's own Q-table.

    ``basis`` says what the action rests on: ``learned``, ``exploration`` (a random
    proposal), or ``no_learned_policy`` with a null action when the caller has
    reported no transition for this state.
    """
    import numpy as np

    _require_biometric_choice(user_id)
    decision = _lazy_optimizer().adapt_realtime(user_id, np.array(req.biometric_state))
    return {"action": decision.action, "basis": decision.basis}


@router.post("/optimize/outcome")
def record_outcome(
    req: OutcomeRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> Any:
    """Report a session reward to the optimiser.

    Persist outcomes per user so learning survives restarts.
    """
    import numpy as np

    from fluctara.intelligence.optimizer import OptimizationGoal
    from fluctara.intelligence.persistence import OptimizerOutcomeStore

    if req.biometric_state is not None:
        _require_biometric_choice(user_id)
    goal = OptimizationGoal(req.goal)
    optimizer = _lazy_optimizer()
    # Replay history first so this live outcome is added exactly once, then record
    # it both in memory and to durable storage for the next process.
    _ensure_hydrated(optimizer, goal, user_id, db)
    state = (
        np.asarray(req.biometric_state, dtype=float) if req.biometric_state is not None else None
    )
    next_state = (
        np.asarray(req.next_biometric_state, dtype=float)
        if req.next_biometric_state is not None
        else None
    )
    optimizer.record_outcome(user_id, goal, req.params, req.reward, state, next_state)
    OptimizerOutcomeStore(db).append(user_id, goal.value, req.params, req.reward)
    return {"status": "ok"}


# --- Effectiveness ---


class EffectivenessRequest(BaseModel):
    """Request body containing baseline readings, session measurements, and scoring goal."""

    baseline: dict[str, Any] = {}
    measurements: dict[str, Any] = {}
    goal: str | None = "relaxation"


def _scoring_values(model: type[Any], values: dict[str, Any], label: str) -> dict[str, Any]:
    """Return the known fields of a caller's baseline or measurements, answering 400 on a bad value.

    Unknown keys are ignored, as before. A known field must be a finite number, and a
    count a whole one: a ``nan`` used to score a session 100, and a string to answer 500.
    """
    kinds = {item.name: item.type for item in fields(model)}
    known: dict[str, Any] = {}
    for key, value in values.items():
        if key not in kinds:
            continue
        if (
            isinstance(value, bool)
            or not isinstance(value, int | float)
            or not math.isfinite(value)
        ):
            raise HTTPException(400, f"{label}[{key!r}] must be a finite number")
        if kinds[key] == "int" and not float(value).is_integer():
            raise HTTPException(400, f"{label}[{key!r}] must be a whole number")
        known[key] = int(value) if kinds[key] == "int" else float(value)
    return known


@router.post("/effectiveness")
def effectiveness(
    req: EffectivenessRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    """Score a session from the caller's baseline and measurements; needs the biometric choice."""
    _require_biometric_choice(user_id)
    from fluctara.intelligence.effectiveness import (
        BiometricBaseline,
        SessionMeasurements,
        score_session,
    )

    baseline = BiometricBaseline(**_scoring_values(BiometricBaseline, req.baseline, "baseline"))
    meas = SessionMeasurements(
        **_scoring_values(SessionMeasurements, req.measurements, "measurements")
    )
    result = score_session(baseline, meas, req.goal)
    return asdict(result)


# --- Continuous Monitor ---


class MonitorSampleRequest(BaseModel):
    """Request body carrying one continuous-monitoring biometric sample."""

    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    session_id: _Label
    heart_rate: float = Field(default=0.0, ge=0.0)
    hrv_sdnn: float = Field(default=0.0, ge=0.0)
    hrv_rmssd: float = Field(default=0.0, ge=0.0)
    stress_level: float = Field(default=0.0, ge=0.0)
    coherence: float = Field(default=0.0, ge=0.0)
    source: _Label = "api"


@router.post("/monitor/start", dependencies=[Depends(prevent_monitor_storage)])
def monitor_start(user_id: str = Depends(get_current_user_id)) -> Any:
    """Begin a continuous-monitoring session for live biometric sampling."""
    with monitor_access(user_id, _lazy_monitor, collect=_require_biometric_choice) as monitor:
        session = monitor.start_session(user_id)
        return {"status": "started", "session_id": session.session_id}


@router.post("/monitor/sample", dependencies=[Depends(prevent_monitor_storage)])
def monitor_sample(req: MonitorSampleRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Ingest one biometric sample into the caller's active monitoring session."""
    import time

    from fluctara.intelligence.monitor import BiometricSample

    with monitor_access(user_id, _lazy_monitor, collect=_require_biometric_choice) as monitor:
        sample = BiometricSample(
            timestamp=time.time(),
            source=req.source,
            heart_rate=req.heart_rate,
            hrv_sdnn=req.hrv_sdnn,
            hrv_rmssd=req.hrv_rmssd,
            stress_level=req.stress_level,
            coherence=req.coherence,
        )
        alerts = monitor.add_sample(req.session_id, sample, user_id=user_id)
        return {"alerts": [asdict(a) for a in alerts]}


@router.get("/monitor/trends/{session_id}", dependencies=[Depends(prevent_monitor_storage)])
def monitor_trends(session_id: str, user_id: str = Depends(get_current_user_id)) -> Any:
    """Return the trend summary for the caller's monitoring session."""
    with monitor_access(user_id, _lazy_monitor) as monitor:
        trends = monitor.get_trends(session_id, user_id=user_id)
        return {"trends": [asdict(t) for t in trends]}


@router.get("/monitor/state/{session_id}", dependencies=[Depends(prevent_monitor_storage)])
def monitor_state(session_id: str, user_id: str = Depends(get_current_user_id)) -> Any:
    """Return the current state of the caller's monitoring session."""
    with monitor_access(user_id, _lazy_monitor) as monitor:
        return monitor.get_state(session_id, user_id=user_id)


@router.post("/monitor/stop/{session_id}", dependencies=[Depends(prevent_monitor_storage)])
def monitor_stop(session_id: str, user_id: str = Depends(get_current_user_id)) -> Any:
    """Stop the caller's monitoring session and return its final summary."""
    with monitor_access(user_id, _lazy_monitor) as monitor:
        return monitor.stop_session(session_id, user_id=user_id)
