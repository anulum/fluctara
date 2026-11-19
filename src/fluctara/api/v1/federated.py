# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Federated Learning API
"""Native federated-learning surface: registry, FedAvg rounds, DP releases.

Persistence
-----------
Participants, experiments and rounds are ORM-backed (``GenericStore``, engine
``"federated"``): every registry route resolves a request-scoped
``ORMFederatedRegistry`` behind ``Depends(get_db)``, so the federation
roster and training history survive restarts. The store import stays
deferred to the first request via a lazy import inside the dependency. The
former module-global dicts are gone. The stateless DP releases
(``/aggregate``, ``/stats/private``) hold no state and take no store.


Authorisation
-------------
Shared registry reads and writes require the existing deployment operator role,
resolved from verified JWT identity and ``FLUCTARA_OPERATOR_USERS``. The default
is fail-closed; ordinary authenticated callers receive 403. Stateless DP releases
remain available to authenticated callers.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from fluctara import dp
from fluctara.api.v1.deps import get_current_user_id, require_operator
from fluctara.db.deps import get_db
from fluctara.federated.aggregation import aggregate_protocol_updates
from fluctara.federated.refusals import FederatedRefusal, FederatedUpdateShapeError

if TYPE_CHECKING:
    from fluctara.federated.orm_registry import ORMFederatedRegistry

router = APIRouter(prefix="/api/v1/federated", tags=["federated"])


def _registry(db: Session = Depends(get_db)) -> ORMFederatedRegistry:
    """Request-scoped ORM-backed federation registry (import deferred)."""
    from fluctara.federated.orm_registry import ORMFederatedRegistry

    return ORMFederatedRegistry(db=db)


# --- Models ---


class LocalUpdate(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    protocol_id: str
    parameters: dict[str, float]
    evs_score: float


class GlobalSyncRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    updates: list[LocalUpdate]
    epsilon: float = Field(1.0, gt=0.0)
    delta: float = Field(1e-5, gt=0.0, lt=1.0)
    clip_norm: float = Field(1.0, gt=0.0)
    mechanism: Literal["laplace", "gaussian"] = "laplace"


class ParticipantCreate(BaseModel):
    display_name: str
    data_samples: int = 0


class ExperimentCreate(BaseModel):
    name: str
    min_participants: int = 2


class RoundSubmit(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    participant_id: str
    weights: list[float]
    num_samples: int = 0


class PrivateStatRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    values: list[float]
    epsilon: float = Field(1.0, gt=0.0)
    delta: float = Field(1e-5, gt=0.0, lt=1.0)
    mechanism: Literal["laplace", "gaussian"] = "laplace"
    lower: float = 0.0
    upper: float = 1.0


# --- Aggregate (Rust-backed with Python floor) ---


@router.post("/aggregate")
async def aggregate_updates(req: GlobalSyncRequest) -> Any:
    """Aggregate local protocol updates into one differentially private release.

    DP-FedAvg: clip each update to ``clip_norm``, average uniformly, add
    noise calibrated to the requested mechanism (Laplace ε-DP or analytic
    Gaussian (ε, δ)-DP). Rust engine when built, identical Python floor
    otherwise.
    """
    result = aggregate_protocol_updates(
        [u.model_dump() for u in req.updates],
        epsilon=req.epsilon,
        delta=req.delta,
        clip_norm=req.clip_norm,
        mechanism=req.mechanism,
    )
    if result is None:
        raise HTTPException(400, "Nothing to aggregate")
    return {
        "protocol_id": result["protocol_id"],
        "parameters": result["parameters"],
        "avg_evs": result["evs_score"],
        "mechanism": req.mechanism,
        "epsilon": req.epsilon,
    }


@router.get("/status", dependencies=[Depends(require_operator)])
async def get_federated_status(store: ORMFederatedRegistry = Depends(_registry)) -> Any:
    """Report the active federation roster count to an authorised operator."""
    return {
        "algorithm": "FedAvg",
        "dp_mechanisms": ["laplace", "gaussian"],
        "active_nodes": store.active_participant_count(),
    }


# --- Participants ---


@router.post("/participants", dependencies=[Depends(require_operator)])
async def create_participant(
    req: ParticipantCreate,
    user_id: str = Depends(get_current_user_id),
    store: ORMFederatedRegistry = Depends(_registry),
) -> Any:
    """Register a participant with the authenticated operator as provenance."""
    return store.create_participant(user_id, req.display_name, req.data_samples)


@router.get("/participants", dependencies=[Depends(require_operator)])
async def list_participants(store: ORMFederatedRegistry = Depends(_registry)) -> Any:
    """Return the deployment federation roster to an authorised operator."""
    return {"participants": store.list_participants()}


@router.get("/participants/{pid}", dependencies=[Depends(require_operator)])
async def get_participant(pid: str, store: ORMFederatedRegistry = Depends(_registry)) -> Any:
    """Read one federation participant after operator authorisation."""
    participant = store.get_participant(pid)
    if participant is None:
        raise HTTPException(404, "Participant not found")
    return participant


@router.post("/participants/{pid}/revoke", dependencies=[Depends(require_operator)])
async def revoke_participant(pid: str, store: ORMFederatedRegistry = Depends(_registry)) -> Any:
    """Revoke a participant after deployment operator authorisation."""
    if store.revoke_participant(pid) is None:
        raise HTTPException(404, "Participant not found")
    return {"revoked": True, "participant_id": pid}


# --- Experiments ---


@router.post("/experiments", dependencies=[Depends(require_operator)])
async def create_experiment(
    req: ExperimentCreate, store: ORMFederatedRegistry = Depends(_registry)
) -> Any:
    """Create a shared federation experiment as an authorised operator."""
    return store.create_experiment(req.name, req.min_participants)


@router.get("/experiments", dependencies=[Depends(require_operator)])
async def list_experiments(store: ORMFederatedRegistry = Depends(_registry)) -> Any:
    """List the shared experiment registry after operator authorisation."""
    return {"experiments": store.list_experiments()}


@router.get("/experiments/{eid}", dependencies=[Depends(require_operator)])
async def get_experiment(eid: str, store: ORMFederatedRegistry = Depends(_registry)) -> Any:
    """Read one shared experiment after operator authorisation."""
    experiment = store.get_experiment(eid)
    if experiment is None:
        raise HTTPException(404, "Experiment not found")
    return experiment


@router.post("/experiments/{eid}/join", dependencies=[Depends(require_operator)])
async def join_experiment(
    eid: str,
    participant_id: str = Query(...),
    store: ORMFederatedRegistry = Depends(_registry),
) -> Any:
    """Enroll an existing participant in an existing shared experiment."""
    if store.get_experiment(eid) is None:
        raise HTTPException(404, "Experiment not found")
    if store.get_participant(participant_id) is None:
        raise HTTPException(404, "Participant not found")
    try:
        joined = store.join_experiment(eid, participant_id)
    except FederatedRefusal as exc:
        raise HTTPException(409, str(exc)) from None
    if joined is None:
        raise HTTPException(404, "Experiment not found")
    return {"joined": True, "experiment_id": eid}


@router.post("/experiments/{eid}/rounds/start", dependencies=[Depends(require_operator)])
async def start_round(eid: str, store: ORMFederatedRegistry = Depends(_registry)) -> Any:
    """Start an experiment round after deployment operator authorisation."""
    try:
        rnd = store.start_round(eid)
    except FederatedRefusal as exc:
        raise HTTPException(409, str(exc)) from None
    if rnd is None:
        raise HTTPException(404, "Experiment not found")
    return rnd


@router.post("/rounds/{rid}/submit", dependencies=[Depends(require_operator)])
async def submit_update(
    rid: str, req: RoundSubmit, store: ORMFederatedRegistry = Depends(_registry)
) -> Any:
    """Record a participant update after deployment operator authorisation."""
    if store.get_round(rid) is None:
        raise HTTPException(404, "Round not found")
    if store.get_participant(req.participant_id) is None:
        raise HTTPException(404, "Participant not found")
    try:
        submitted = store.submit_update(rid, req.participant_id, req.weights, req.num_samples)
    except FederatedRefusal as exc:
        raise HTTPException(409, str(exc)) from None
    except FederatedUpdateShapeError as exc:
        raise HTTPException(422, str(exc)) from None
    if submitted is None:
        raise HTTPException(404, "Round not found")
    return {"submitted": True, "round_id": rid}


@router.post("/rounds/{rid}/aggregate", dependencies=[Depends(require_operator)])
async def aggregate_round(rid: str, store: ORMFederatedRegistry = Depends(_registry)) -> Any:
    """Aggregate the shared round after deployment operator authorisation."""
    if store.get_round(rid) is None:
        raise HTTPException(404, "Round not found")
    try:
        rnd = store.aggregate_round(rid)
    except FederatedRefusal as exc:
        raise HTTPException(409, str(exc)) from None
    if rnd is None:
        raise HTTPException(400, "No submissions to aggregate")
    return {"round_id": rid, "global_weights": rnd["global_weights"]}


@router.get("/rounds/{rid}", dependencies=[Depends(require_operator)])
async def get_round(rid: str, store: ORMFederatedRegistry = Depends(_registry)) -> Any:
    """Read the shared round after deployment operator authorisation."""
    rnd = store.get_round(rid)
    if rnd is None:
        raise HTTPException(404, "Round not found")
    return rnd


@router.get("/experiments/{eid}/history", dependencies=[Depends(require_operator)])
async def get_experiment_history(eid: str, store: ORMFederatedRegistry = Depends(_registry)) -> Any:
    """Read the shared experiment history after operator authorisation."""
    experiment = store.get_experiment(eid)
    if experiment is None:
        raise HTTPException(404, "Experiment not found")
    return {"experiment_id": eid, "rounds": store.rounds_by_ids(experiment["rounds"])}


@router.get("/experiments/{eid}/privacy", dependencies=[Depends(require_operator)])
async def get_privacy_report(eid: str, store: ORMFederatedRegistry = Depends(_registry)) -> Any:
    """Honest privacy accounting for this surface.

    Rounds on this surface aggregate WITHOUT differential privacy (plain
    sample-weighted FedAvg) — reporting a spent Laplace budget here would be
    fabrication. The DP releases live on ``/aggregate`` and
    ``/stats/private``, which carry their own request-scoped budgets.
    """
    if store.get_experiment(eid) is None:
        raise HTTPException(404, "Experiment not found")
    return {
        "experiment_id": eid,
        "mechanism": "none",
        "epsilon_spent": 0.0,
        "rounds_apply_dp": False,
        "dp_endpoints": ["/api/v1/federated/aggregate", "/api/v1/federated/stats/private"],
    }


# --- Private statistics ---


@router.post("/stats/private")
async def private_statistic(req: PrivateStatRequest) -> Any:
    """Differentially private mean of the submitted values.

    Values are clamped to ``[lower, upper]`` — a DP mean over unbounded
    values has no finite sensitivity — and the release is noised with the
    requested mechanism at sensitivity ``(upper − lower)/n`` (replace-one
    adjacency). Only the noised mean is returned.
    """
    if not req.values:
        raise HTTPException(400, "Empty values")
    if not (math.isfinite(req.lower) and math.isfinite(req.upper) and req.lower < req.upper):
        raise HTTPException(400, "Bounds must be finite with lower < upper")
    clamped = [
        min(max(v if math.isfinite(v) else req.lower, req.lower), req.upper) for v in req.values
    ]
    n = len(clamped)
    mean = sum(clamped) / n
    sensitivity = (req.upper - req.lower) / n
    if req.mechanism == "laplace":
        noised = mean + dp.sample_laplace(dp.laplace_scale(req.epsilon, sensitivity))
    else:
        sigma = dp.analytic_gaussian_sigma(req.epsilon, req.delta, sensitivity)
        noised = mean + dp.add_gaussian_noise([0.0], sigma)[0]
    return {
        "mean": noised,
        "epsilon": req.epsilon,
        "n": n,
        "mechanism": req.mechanism,
        "sensitivity": sensitivity,
    }
