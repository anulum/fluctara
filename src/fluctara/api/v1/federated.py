# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Federated Learning API

from __future__ import annotations

import math
import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from fluctara import dp
from fluctara.api.v1.deps import get_current_user_id
from fluctara.federated.aggregation import aggregate_protocol_updates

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
    participant_id: str
    weights: list[float]
    num_samples: int = 0


class PrivateStatRequest(BaseModel):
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


@router.get("/status")
async def get_federated_status() -> Any:
    active = sum(1 for p in _participants.values() if not p["revoked"])
    return {
        "algorithm": "FedAvg",
        "dp_mechanisms": ["laplace", "gaussian"],
        "active_nodes": active,
    }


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
    """Honest privacy accounting for this surface.

    Rounds on this in-memory surface aggregate WITHOUT differential privacy
    (plain sample-weighted FedAvg) — reporting a spent Laplace budget here
    would be fabrication. The DP releases live on ``/aggregate`` and
    ``/stats/private``, which carry their own request-scoped budgets.
    """
    if eid not in _experiments:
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
