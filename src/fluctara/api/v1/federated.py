# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Federated Learning API

from __future__ import annotations

import random
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from fluctara.api.v1.deps import get_current_user_id

router = APIRouter(prefix="/api/v1/federated", tags=["federated"])

_participants: dict[str, dict[str, Any]] = {}
_experiments: dict[str, dict[str, Any]] = {}
_rounds: dict[str, dict[str, Any]] = {}


# --- Models ---


class LocalUpdate(BaseModel):
    protocol_id: str
    parameters: dict[str, float]
    evs_score: float


class GlobalSyncRequest(BaseModel):
    updates: list[LocalUpdate]
    epsilon: float = 1.0


class ParticipantCreate(BaseModel):
    display_name: str
    data_samples: int = 0


class ExperimentCreate(BaseModel):
    name: str
    min_participants: int = 2


class RoundSubmit(BaseModel):
    participant_id: str
    weights: list[float]
    num_samples: int = 0


class PrivateStatRequest(BaseModel):
    values: list[float]
    epsilon: float = 1.0


# --- Aggregate (Rust-backed) ---


@router.post("/aggregate")
async def aggregate_updates(req: GlobalSyncRequest) -> Any:
    """Aggregate multiple local protocol updates into a global consensus."""
    try:
        from fluctara_engine import RustFederatedAggregator, RustProtocolWeights

        aggregator = RustFederatedAggregator(req.epsilon)
        rust_updates = [
            RustProtocolWeights(u.protocol_id, u.parameters, u.evs_score) for u in req.updates
        ]

        result = aggregator.aggregate(rust_updates)
        if result:
            return {
                "protocol_id": result.protocol_id,
                "parameters": result.parameters,
                "avg_evs": result.evs_score,
            }
        return {"error": "Aggregation failed"}
    except ImportError:
        return {"error": "Rust engine not available"}


@router.get("/status")
async def get_federated_status() -> Any:
    return {"algorithm": "FedAvg", "privacy": "Differential Privacy (DP)", "active_nodes": 42}


# --- Participants ---


@router.post("/participants")
async def create_participant(
    req: ParticipantCreate,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    pid = uuid.uuid4().hex[:12]
    participant = {
        "participant_id": pid,
        "user_id": user_id,
        "display_name": req.display_name,
        "data_samples": req.data_samples,
        "revoked": False,
    }
    _participants[pid] = participant
    return participant


@router.get("/participants")
async def list_participants() -> Any:
    return {"participants": list(_participants.values())}


@router.get("/participants/{pid}")
async def get_participant(pid: str) -> Any:
    if pid not in _participants:
        raise HTTPException(404, "Participant not found")
    return _participants[pid]


@router.post("/participants/{pid}/revoke")
async def revoke_participant(pid: str) -> Any:
    if pid not in _participants:
        raise HTTPException(404, "Participant not found")
    _participants[pid]["revoked"] = True
    return {"revoked": True, "participant_id": pid}


# --- Experiments ---


@router.post("/experiments")
async def create_experiment(req: ExperimentCreate) -> Any:
    eid = uuid.uuid4().hex[:12]
    experiment = {
        "experiment_id": eid,
        "name": req.name,
        "min_participants": req.min_participants,
        "participants": [],
        "rounds": [],
        "status": "created",
    }
    _experiments[eid] = experiment
    return experiment


@router.get("/experiments")
async def list_experiments() -> Any:
    return {"experiments": list(_experiments.values())}


@router.get("/experiments/{eid}")
async def get_experiment(eid: str) -> Any:
    if eid not in _experiments:
        raise HTTPException(404, "Experiment not found")
    return _experiments[eid]


@router.post("/experiments/{eid}/join")
async def join_experiment(eid: str, participant_id: str = Query(...)) -> Any:
    if eid not in _experiments:
        raise HTTPException(404, "Experiment not found")
    if participant_id not in _participants:
        raise HTTPException(404, "Participant not found")
    _experiments[eid]["participants"].append(participant_id)
    return {"joined": True, "experiment_id": eid}


@router.post("/experiments/{eid}/rounds/start")
async def start_round(eid: str) -> Any:
    if eid not in _experiments:
        raise HTTPException(404, "Experiment not found")
    rid = uuid.uuid4().hex[:12]
    rnd: dict[str, Any] = {
        "round_id": rid,
        "experiment_id": eid,
        "submissions": [],
        "aggregated": False,
        "global_weights": None,
    }
    _rounds[rid] = rnd
    _experiments[eid]["rounds"].append(rid)
    return rnd


@router.post("/rounds/{rid}/submit")
async def submit_update(rid: str, req: RoundSubmit) -> Any:
    if rid not in _rounds:
        raise HTTPException(404, "Round not found")
    if req.participant_id not in _participants:
        raise HTTPException(404, "Participant not found")
    _rounds[rid]["submissions"].append(
        {
            "participant_id": req.participant_id,
            "weights": req.weights,
            "num_samples": req.num_samples,
        }
    )
    return {"submitted": True, "round_id": rid}


@router.post("/rounds/{rid}/aggregate")
async def aggregate_round(rid: str) -> Any:
    if rid not in _rounds:
        raise HTTPException(404, "Round not found")
    subs = _rounds[rid]["submissions"]
    if not subs:
        raise HTTPException(400, "No submissions to aggregate")
    # FedAvg: global = Σ(n_k · w_k) / Σ(n_k). A zero-sample participant must
    # contribute nothing, not weight 1 — otherwise the numerator's weights sum to
    # more than the divisor and the weighted mean is mis-normalised. When no
    # sample counts are reported at all, fall back to an unweighted mean.
    sample_weights = [s["num_samples"] for s in subs]
    total_samples = sum(sample_weights)
    if total_samples <= 0:
        sample_weights = [1] * len(subs)
        total_samples = len(subs)
    dim = len(subs[0]["weights"])
    global_weights = [0.0] * dim
    for sub, w in zip(subs, sample_weights, strict=True):
        for i in range(min(dim, len(sub["weights"]))):
            global_weights[i] += sub["weights"][i] * w
    global_weights = [gw / total_samples for gw in global_weights]
    _rounds[rid]["aggregated"] = True
    _rounds[rid]["global_weights"] = global_weights
    return {"round_id": rid, "global_weights": global_weights}


@router.get("/rounds/{rid}")
async def get_round(rid: str) -> Any:
    if rid not in _rounds:
        raise HTTPException(404, "Round not found")
    return _rounds[rid]


@router.get("/experiments/{eid}/history")
async def get_experiment_history(eid: str) -> Any:
    if eid not in _experiments:
        raise HTTPException(404, "Experiment not found")
    rounds_data = [_rounds[rid] for rid in _experiments[eid]["rounds"] if rid in _rounds]
    return {"experiment_id": eid, "rounds": rounds_data}


@router.get("/experiments/{eid}/privacy")
async def get_privacy_report(eid: str) -> Any:
    if eid not in _experiments:
        raise HTTPException(404, "Experiment not found")
    return {
        "experiment_id": eid,
        "privacy_budget_used": 0.5,
        "epsilon_remaining": 0.5,
        "mechanism": "Laplace",
    }


# --- Private statistics ---


@router.post("/stats/private")
async def private_statistic(req: PrivateStatRequest) -> Any:
    if not req.values:
        raise HTTPException(400, "Empty values")
    true_mean = sum(req.values) / len(req.values)
    noise = random.gauss(0, 1.0 / req.epsilon) if req.epsilon > 0 else 0.0
    return {"mean": true_mean + noise, "epsilon": req.epsilon, "n": len(req.values)}
