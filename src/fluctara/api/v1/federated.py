# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Federated
"""REST endpoints for federated privacy � ORM-backed."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from fluctara.db.deps import Session, get_db
from fluctara.federated.engine import FederatedEngine
from fluctara.federated.orm_engine import ORMFederatedEngine

router = APIRouter(prefix="/api/v1/federated", tags=["federated"])

_inmem: FederatedEngine | None = None


def _get_inmem() -> FederatedEngine:
    global _inmem
    if _inmem is None:
        _inmem = FederatedEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMFederatedEngine:
    return ORMFederatedEngine(db=db)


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
def register_participant(req: ParticipantRequest) -> Any:
    from dataclasses import asdict

    p = _get_inmem().register_participant(req.user_id, req.display_name, req.data_samples)
    return asdict(p)


@router.get("/participants")
def list_participants(status: str | None = None) -> Any:
    return {"participants": _get_inmem().list_participants(status)}


@router.get("/participants/{participant_id}")
def get_participant(participant_id: str) -> Any:
    p = _get_inmem().get_participant(participant_id)
    if not p:
        raise HTTPException(404, "Participant not found")
    return p


@router.post("/participants/{participant_id}/revoke")
def revoke_participant(participant_id: str) -> Any:
    if not _get_inmem().revoke_participant(participant_id):
        raise HTTPException(404, "Participant not found")
    return {"revoked": True}


@router.post("/experiments")
def create_experiment(req: ExperimentRequest) -> Any:
    from dataclasses import asdict

    exp = _get_inmem().create_experiment(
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
def list_experiments() -> Any:
    return {"experiments": _get_inmem().list_experiments()}


@router.get("/experiments/{experiment_id}")
def get_experiment(experiment_id: str) -> Any:
    e = _get_inmem().get_experiment(experiment_id)
    if not e:
        raise HTTPException(404, "Experiment not found")
    return e


@router.post("/experiments/{experiment_id}/join")
def join_experiment(experiment_id: str, participant_id: str) -> Any:
    if not _get_inmem().join_experiment(experiment_id, participant_id):
        raise HTTPException(400, "Cannot join (not found, inactive, or revoked)")
    return {"joined": True}


@router.post("/experiments/{experiment_id}/rounds/start")
def start_round(experiment_id: str) -> Any:
    from dataclasses import asdict

    rnd = _get_inmem().start_round(experiment_id)
    if not rnd:
        raise HTTPException(
            400, "Cannot start round (budget exhausted or insufficient participants)"
        )
    return asdict(rnd)


@router.post("/rounds/{round_id}/submit")
def submit_update(round_id: str, req: UpdateRequest) -> Any:
    from dataclasses import asdict

    u = _get_inmem().submit_update(
        round_id, req.participant_id, req.weights, req.num_samples, req.loss
    )
    if not u:
        raise HTTPException(400, "Cannot submit (round not collecting or participant not enrolled)")
    return asdict(u)


@router.post("/rounds/{round_id}/aggregate")
def aggregate_round(round_id: str) -> Any:
    from dataclasses import asdict

    rnd = _get_inmem().aggregate_round(round_id)
    if not rnd:
        raise HTTPException(400, "Cannot aggregate (no updates or round not found)")
    return asdict(rnd)


@router.get("/rounds/{round_id}")
def get_round(round_id: str) -> Any:
    r = _get_inmem().get_round(round_id)
    if not r:
        raise HTTPException(404, "Round not found")
    return r


@router.get("/experiments/{experiment_id}/history")
def training_history(experiment_id: str) -> Any:
    return {"rounds": _get_inmem().training_history(experiment_id)}


@router.get("/experiments/{experiment_id}/privacy")
def privacy_report(experiment_id: str) -> Any:
    r = _get_inmem().privacy_report(experiment_id)
    if not r:
        raise HTTPException(404, "Experiment not found")
    return r


@router.post("/stats/private")
def private_statistic(req: PrivateStatRequest) -> Any:
    return _get_inmem().compute_private_statistic(req.values, req.epsilon, req.mechanism)
