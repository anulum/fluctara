# Fluctara Engine
# Copyright (c) 2023-2026 Miroslav Sotek. All rights reserved.
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for federated privacy (participants, experiments, rounds, DP reports)."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from fluctara.federated.engine import FederatedEngine

router = APIRouter(prefix="/api/v1/federated", tags=["federated"])

_engine: FederatedEngine | None = None


def _lazy() -> FederatedEngine:
    global _engine
    if _engine is None:
        _engine = FederatedEngine()
    return _engine


class ParticipantRequest(BaseModel):
    user_id: str
    display_name: str
    data_samples: int = 0


class ExperimentRequest(BaseModel):
    name: str
    description: str = ""
    aggregation: str = "fed_avg"
    privacy_mechanism: str = "gaussian"
    epsilon_total: float = 10.0
    delta: float = 1e-5
    min_participants: int = 2


class UpdateRequest(BaseModel):
    participant_id: str
    weights: list[float]
    num_samples: int = 1
    loss: float = 0.0


class PrivateStatRequest(BaseModel):
    values: list[float]
    epsilon: float = 1.0
    mechanism: str = "gaussian"


@router.post("/participants")
def register_participant(req: ParticipantRequest):
    p = _lazy().register_participant(req.user_id, req.display_name, req.data_samples)
    return asdict(p)


@router.get("/participants")
def list_participants(status: str | None = None):
    return {"participants": _lazy().list_participants(status)}


@router.get("/participants/{participant_id}")
def get_participant(participant_id: str):
    p = _lazy().get_participant(participant_id)
    if not p:
        raise HTTPException(404, "Participant not found")
    return p


@router.post("/participants/{participant_id}/revoke")
def revoke_participant(participant_id: str):
    if not _lazy().revoke_participant(participant_id):
        raise HTTPException(404, "Participant not found")
    return {"revoked": True}


@router.post("/experiments")
def create_experiment(req: ExperimentRequest):
    exp = _lazy().create_experiment(
        req.name,
        req.description,
        req.aggregation,
        req.privacy_mechanism,
        req.epsilon_total,
        req.delta,
        req.min_participants,
    )
    return asdict(exp)


@router.get("/experiments")
def list_experiments():
    return {"experiments": _lazy().list_experiments()}


@router.get("/experiments/{experiment_id}")
def get_experiment(experiment_id: str):
    e = _lazy().get_experiment(experiment_id)
    if not e:
        raise HTTPException(404, "Experiment not found")
    return e


@router.post("/experiments/{experiment_id}/join")
def join_experiment(experiment_id: str, participant_id: str):
    if not _lazy().join_experiment(experiment_id, participant_id):
        raise HTTPException(400, "Cannot join (not found, inactive, or revoked)")
    return {"joined": True}


@router.post("/experiments/{experiment_id}/rounds/start")
def start_round(experiment_id: str):
    rnd = _lazy().start_round(experiment_id)
    if not rnd:
        raise HTTPException(
            400, "Cannot start round (budget exhausted or insufficient participants)"
        )
    return asdict(rnd)


@router.post("/rounds/{round_id}/submit")
def submit_update(round_id: str, req: UpdateRequest):
    u = _lazy().submit_update(round_id, req.participant_id, req.weights, req.num_samples, req.loss)
    if not u:
        raise HTTPException(400, "Cannot submit (round not collecting or participant not enrolled)")
    return asdict(u)


@router.post("/rounds/{round_id}/aggregate")
def aggregate_round(round_id: str):
    rnd = _lazy().aggregate_round(round_id)
    if not rnd:
        raise HTTPException(400, "Cannot aggregate (no updates or round not found)")
    return asdict(rnd)


@router.get("/rounds/{round_id}")
def get_round(round_id: str):
    r = _lazy().get_round(round_id)
    if not r:
        raise HTTPException(404, "Round not found")
    return r


@router.get("/experiments/{experiment_id}/history")
def training_history(experiment_id: str):
    return {"rounds": _lazy().training_history(experiment_id)}


@router.get("/experiments/{experiment_id}/privacy")
def privacy_report(experiment_id: str):
    r = _lazy().privacy_report(experiment_id)
    if not r:
        raise HTTPException(404, "Experiment not found")
    return r


@router.post("/stats/private")
def private_statistic(req: PrivateStatRequest):
    return _lazy().compute_private_statistic(req.values, req.epsilon, req.mechanism)
