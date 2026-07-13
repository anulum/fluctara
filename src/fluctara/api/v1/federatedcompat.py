# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Federated Learning Standalone Compatibility (Batch E Phase 3)
"""Standalone-compatible /api/v3/federated/* routes (Phase 61).

Mirrors the contract surface of CCW Standalone `add_phase61_endpoints.py`
— participants, experiments with FL aggregation strategies, training
rounds with weight submission and aggregation, differential privacy
budget tracking, and per-experiment privacy reports.

**Authorisation (lead first):**
- Every ``/api/v3/federated/*`` route is behind the global
  ``AuthMiddleware`` (the prefix is not exempt), so
  ``request.state.user_id`` — the researcher / operator account driving
  the federation — is always populated. The **experiment** is the tenant
  root: ``create_experiment`` stamps the caller as its ``owner`` in the
  module-global ``_experiment_owner`` map, and every training round is
  owned transitively through its ``experiment_id``. A **participant** is
  owned by whoever registered it (``_participant_owner``). Each route that
  reads or mutates an experiment / round / participant resolves ownership
  and returns an indistinguishable 404 (or the conflated 400 shared with
  the missing-resource path for drop / add / start / submit / aggregate)
  for a resource the caller does not own, so no tenant can read another
  tenant's model weights, aggregated updates, differential-privacy budget,
  privacy report, or training history, nor start / aggregate rounds
  against it (which would charge the victim's epsilon budget — a
  denial-of-privacy-budget attack — or poison its global model). ``/status``
  counts are scoped to the caller's own resources. The owner never lives
  on the records themselves and is never serialised, so the wire shape is
  byte-identical to the standalone /api/v3/federated contract.

**Caveats:**
- Closed-form stub only — NO real federated training, NO real weight
  exchange protocol, NO real cryptographic aggregation. The "model
  weights" submitted via /rounds/{id}/updates are stored as plain
  JSON dicts and "aggregated" via simple per-key arithmetic mean.
- Differential privacy noise is NOT actually applied to weights.
  Epsilon budget tracking IS implemented but the privacy guarantees
  are nominal — the compat shim does not call any DP library.
- /private-stats returns deterministic mean/std/min/max from the
  raw input list with epsilon recorded but not enforced. It holds no
  stored state, so it needs no per-object ownership gate (the
  middleware already blocks anonymous callers).
- Tests verify SHAPE only — they do NOT verify FL training
  correctness or DP soundness.
"""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime
from enum import StrEnum
from threading import RLock
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v3/federated", tags=["federated-learning"])


# -----------------------------------------------------------------------------
# Enums — match standalone phase61_federated_privacy.py
# -----------------------------------------------------------------------------


class ParticipantStatus(StrEnum):
    ACTIVE = "active"
    IDLE = "idle"
    DROPPED = "dropped"


class AggregationStrategy(StrEnum):
    FED_AVG = "fed_avg"
    FED_PROX = "fed_prox"
    WEIGHTED_AVG = "weighted_avg"


class PrivacyMechanism(StrEnum):
    NONE = "none"
    GAUSSIAN = "gaussian"
    LAPLACE = "laplace"


class FLRoundStatus(StrEnum):
    PENDING = "pending"
    TRAINING = "training"
    AGGREGATING = "aggregating"
    COMPLETED = "completed"
    FAILED = "failed"


# -----------------------------------------------------------------------------
# In-memory state
# -----------------------------------------------------------------------------

_LOCK = RLock()
_participants: dict[str, dict[str, Any]] = {}
_experiments: dict[str, dict[str, Any]] = {}
_rounds: dict[str, dict[str, Any]] = {}
# Tenant ownership, kept out of the records so the wire shape is unchanged.
# A participant is owned by whoever registered it; an experiment by whoever
# created it; a round transitively through its ``experiment_id``.
_participant_owner: dict[str, str] = {}
_experiment_owner: dict[str, str] = {}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _parse_enum(value: str, enum_cls: type[StrEnum], field_name: str) -> Any:
    try:
        return enum_cls(value)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid {field_name}: {value}") from exc


def _require_participant(pid: str, owner: str) -> dict[str, Any]:
    """Return the participant only when ``owner`` registered it.

    A participant owned by another account is treated exactly like a missing
    one (404 ``Participant not found``) so a caller cannot probe which
    participant ids exist across the federation.
    """
    participant = _participants.get(pid)
    if participant is None or _participant_owner.get(pid) != owner:
        raise HTTPException(404, "Participant not found")
    return participant


def _require_experiment(exp_id: str, owner: str) -> dict[str, Any]:
    """Return the experiment only when ``owner`` created it.

    An experiment owned by another account is indistinguishable from a
    missing one (404 ``Experiment not found``), so its configuration,
    differential-privacy budget, and training history stay confidential.
    """
    exp = _experiments.get(exp_id)
    if exp is None or _experiment_owner.get(exp_id) != owner:
        raise HTTPException(404, "Experiment not found")
    return exp


def _require_round(round_id: str, owner: str) -> dict[str, Any]:
    """Return the round only when ``owner`` owns its parent experiment.

    Rounds carry no owner of their own — a round is owned by whoever owns
    the experiment named in its ``experiment_id`` — so a round of another
    tenant's experiment is a 404 ``Round not found``.
    """
    r = _rounds.get(round_id)
    if r is None or _experiment_owner.get(r["experiment_id"]) != owner:
        raise HTTPException(404, "Round not found")
    return r


# -----------------------------------------------------------------------------
# Request models
# -----------------------------------------------------------------------------


class RegisterParticipantRequest(BaseModel):
    node_name: str = Field(..., min_length=1, max_length=200)
    data_size: int = Field(0, ge=0)


class CreateExperimentRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    model_type: str = Field(..., min_length=1)
    strategy: str = "fed_avg"
    privacy_mechanism: str = "gaussian"
    epsilon: float = Field(1.0, gt=0.0, le=100.0)
    delta: float = Field(1e-5, gt=0.0, lt=1.0)
    participant_ids: list[str] | None = None


class SubmitUpdateRequest(BaseModel):
    participant_id: str = Field(..., min_length=1)
    weights: dict[str, float]
    metrics: dict[str, float] | None = None
    data_size: int = Field(0, ge=0)


class PrivateStatsRequest(BaseModel):
    values: list[float] = Field(..., min_length=1)
    epsilon: float = Field(1.0, gt=0.0, le=100.0)
    mechanism: str = "gaussian"


# -----------------------------------------------------------------------------
# Status
# -----------------------------------------------------------------------------


@router.get("/status")
def federated_status(http_request: Request) -> dict[str, Any]:
    owner: str = http_request.state.user_id
    with _LOCK:
        own_eids = {eid for eid, o in _experiment_owner.items() if o == owner}
        return {
            "status": "healthy",
            "engine": "Federated Learning",
            "version": "1.0.0",
            "total_participants": sum(
                1 for pid in _participants if _participant_owner.get(pid) == owner
            ),
            "total_experiments": len(own_eids),
            "total_rounds": sum(1 for r in _rounds.values() if r["experiment_id"] in own_eids),
            "strategies": [s.value for s in AggregationStrategy],
            "privacy_mechanisms": [p.value for p in PrivacyMechanism],
        }


# -----------------------------------------------------------------------------
# Participants
# -----------------------------------------------------------------------------


@router.post("/participants")
def register_participant(
    request: RegisterParticipantRequest,
    http_request: Request,
) -> dict[str, Any]:
    owner: str = http_request.state.user_id
    pid = f"par_{uuid.uuid4().hex[:12]}"
    record = {
        "id": pid,
        "node_name": request.node_name,
        "data_size": request.data_size,
        "status": ParticipantStatus.ACTIVE.value,
        "registered_at": _now_iso(),
    }
    with _LOCK:
        _participants[pid] = record
        _participant_owner[pid] = owner
    return dict(record)


@router.get("/participants")
def list_participants(
    http_request: Request,
    status: str | None = Query(None),
) -> dict[str, Any]:
    owner: str = http_request.state.user_id
    st = _parse_enum(status, ParticipantStatus, "status").value if status else None
    with _LOCK:
        items = [
            dict(p)
            for pid, p in _participants.items()
            if _participant_owner.get(pid) == owner and (st is None or p["status"] == st)
        ]
    return {"participants": items}


@router.get("/participants/{pid}")
def get_participant(pid: str, http_request: Request) -> dict[str, Any]:
    owner: str = http_request.state.user_id
    with _LOCK:
        p = _require_participant(pid, owner)
        return dict(p)


@router.post("/participants/{pid}/drop")
def drop_participant(pid: str, http_request: Request) -> dict[str, Any]:
    owner: str = http_request.state.user_id
    with _LOCK:
        p = _participants.get(pid)
        # A participant the caller does not own is indistinguishable from a
        # missing one (both the conflated 400), so ownership is not disclosed.
        if (
            p is None
            or _participant_owner.get(pid) != owner
            or p["status"] == ParticipantStatus.DROPPED.value
        ):
            raise HTTPException(400, "Cannot drop participant")
        p["status"] = ParticipantStatus.DROPPED.value
    return {"dropped": True}


# -----------------------------------------------------------------------------
# Experiments
# -----------------------------------------------------------------------------


def _build_experiment_record(
    request: CreateExperimentRequest,
    strategy: AggregationStrategy,
    mechanism: PrivacyMechanism,
) -> dict[str, Any]:
    exp_id = f"exp_{uuid.uuid4().hex[:12]}"
    return {
        "id": exp_id,
        "name": request.name,
        "model_type": request.model_type,
        "strategy": strategy.value,
        "privacy_mechanism": mechanism.value,
        "current_round": 0,
        "participant_ids": list(request.participant_ids or []),
        "dp_budget": {
            "epsilon": request.epsilon,
            "delta": request.delta,
            "epsilon_spent": 0.0,
            "remaining": request.epsilon,
            "exhausted": False,
        },
        "created_at": _now_iso(),
    }


@router.post("/experiments")
def create_experiment(request: CreateExperimentRequest, http_request: Request) -> dict[str, Any]:
    owner: str = http_request.state.user_id
    strategy = _parse_enum(request.strategy, AggregationStrategy, "strategy")
    mechanism = _parse_enum(request.privacy_mechanism, PrivacyMechanism, "privacy_mechanism")
    record = _build_experiment_record(request, strategy, mechanism)
    with _LOCK:
        # Optional pre-validation: warn but allow unknown participant_ids
        _experiments[record["id"]] = record
        _experiment_owner[record["id"]] = owner
    return {"id": record["id"], "name": record["name"]}


@router.get("/experiments")
def list_experiments(http_request: Request) -> dict[str, Any]:
    owner: str = http_request.state.user_id
    with _LOCK:
        items = [
            {
                "id": e["id"],
                "name": e["name"],
                "model_type": e["model_type"],
                "strategy": e["strategy"],
                "current_round": e["current_round"],
                "participants": len(e["participant_ids"]),
            }
            for eid, e in _experiments.items()
            if _experiment_owner.get(eid) == owner
        ]
    return {"experiments": items}


@router.get("/experiments/{exp_id}")
def get_experiment(exp_id: str, http_request: Request) -> dict[str, Any]:
    owner: str = http_request.state.user_id
    with _LOCK:
        exp = _require_experiment(exp_id, owner)
        return {
            "id": exp["id"],
            "name": exp["name"],
            "model_type": exp["model_type"],
            "strategy": exp["strategy"],
            "privacy_mechanism": exp["privacy_mechanism"],
            "current_round": exp["current_round"],
            "participant_ids": list(exp["participant_ids"]),
            "dp_budget": dict(exp["dp_budget"]),
        }


@router.post("/experiments/{exp_id}/participants/{pid}")
def add_participant_to_experiment(exp_id: str, pid: str, http_request: Request) -> dict[str, Any]:
    owner: str = http_request.state.user_id
    with _LOCK:
        exp = _experiments.get(exp_id)
        # Both the experiment and the participant must be the caller's own;
        # any miss conflates to the same 400 as an unknown id, so neither a
        # foreign experiment nor a foreign participant can be probed.
        if (
            exp is None
            or _experiment_owner.get(exp_id) != owner
            or _participant_owner.get(pid) != owner
        ):
            raise HTTPException(400, "Cannot add participant")
        if pid not in exp["participant_ids"]:
            exp["participant_ids"].append(pid)
    return {"added": True}


# -----------------------------------------------------------------------------
# Rounds
# -----------------------------------------------------------------------------


@router.post("/experiments/{exp_id}/rounds")
def start_round(exp_id: str, http_request: Request) -> dict[str, Any]:
    owner: str = http_request.state.user_id
    with _LOCK:
        exp = _experiments.get(exp_id)
        # A foreign experiment conflates to the same 400 as a missing one.
        if exp is None or _experiment_owner.get(exp_id) != owner or exp["dp_budget"]["exhausted"]:
            raise HTTPException(400, "Cannot start round (experiment missing or budget exhausted)")
        round_id = f"rnd_{uuid.uuid4().hex[:12]}"
        exp["current_round"] += 1
        record = {
            "id": round_id,
            "experiment_id": exp_id,
            "round_number": exp["current_round"],
            "status": FLRoundStatus.TRAINING.value,
            "participant_ids": list(exp["participant_ids"]),
            "updates": [],
            "epsilon_cost": 0.0,
            "global_metrics": {},
            "aggregated_weights": {},
            "started_at": _now_iso(),
        }
        _rounds[round_id] = record
    return {
        "id": round_id,
        "round_number": record["round_number"],
        "status": record["status"],
    }


@router.get("/rounds/{round_id}")
def get_round(round_id: str, http_request: Request) -> dict[str, Any]:
    owner: str = http_request.state.user_id
    with _LOCK:
        r = _require_round(round_id, owner)
        return {
            "id": r["id"],
            "round_number": r["round_number"],
            "status": r["status"],
            "participants": len(r["participant_ids"]),
            "updates": len(r["updates"]),
            "epsilon_cost": r["epsilon_cost"],
            "global_metrics": dict(r["global_metrics"]),
        }


@router.post("/rounds/{round_id}/updates")
def submit_update(
    round_id: str, request: SubmitUpdateRequest, http_request: Request
) -> dict[str, Any]:
    owner: str = http_request.state.user_id
    with _LOCK:
        r = _rounds.get(round_id)
        # A round of a foreign experiment conflates to the same 400 as a
        # missing or non-training round, so no weight update can poison it.
        if (
            r is None
            or _experiment_owner.get(r["experiment_id"]) != owner
            or r["status"] != FLRoundStatus.TRAINING.value
        ):
            raise HTTPException(400, "Cannot submit update")
        if request.participant_id not in r["participant_ids"]:
            raise HTTPException(400, "Cannot submit update")
        r["updates"].append(
            {
                "participant_id": request.participant_id,
                "weights": dict(request.weights),
                "metrics": dict(request.metrics or {}),
                "data_size": request.data_size,
                "submitted_at": _now_iso(),
            }
        )
    return {"submitted": True}


def _aggregate_weights(updates: list[dict[str, Any]]) -> dict[str, float]:
    """Per-key arithmetic mean across submitted updates.

    Caller invariant: `updates` is always non-empty — aggregate_round
    raises 400 before calling this helper when no updates exist.
    """
    accum: dict[str, float] = {}
    for upd in updates:
        for k, v in upd["weights"].items():
            accum[k] = accum.get(k, 0.0) + float(v)
    n = len(updates)
    return {k: round(v / n, 6) for k, v in accum.items()}


def _average_metrics(updates: list[dict[str, Any]]) -> dict[str, float]:
    metric_sums: dict[str, float] = {}
    metric_counts: dict[str, int] = {}
    for upd in updates:
        for k, v in upd["metrics"].items():
            metric_sums[k] = metric_sums.get(k, 0.0) + float(v)
            metric_counts[k] = metric_counts.get(k, 0) + 1
    return {k: round(metric_sums[k] / metric_counts[k], 6) for k in metric_sums}


@router.post("/experiments/{exp_id}/rounds/{round_id}/aggregate")
def aggregate_round(exp_id: str, round_id: str, http_request: Request) -> dict[str, Any]:
    owner: str = http_request.state.user_id
    with _LOCK:
        exp = _experiments.get(exp_id)
        r = _rounds.get(round_id)
        # The experiment must be the caller's own AND the round must belong to
        # it — this both blocks charging a foreign tenant's epsilon budget and
        # prevents aggregating a round under the wrong experiment. Any miss is
        # the same 400 as no-updates, so nothing is disclosed.
        if (
            exp is None
            or _experiment_owner.get(exp_id) != owner
            or r is None
            or r["experiment_id"] != exp_id
            or not r["updates"]
        ):
            raise HTTPException(400, "Cannot aggregate (missing data or no updates)")
        r["aggregated_weights"] = _aggregate_weights(r["updates"])
        r["global_metrics"] = _average_metrics(r["updates"])
        # Charge epsilon per round (simple linear model — NOT real DP composition)
        epsilon_cost = round(exp["dp_budget"]["epsilon"] / 10.0, 4)
        r["epsilon_cost"] = epsilon_cost
        budget = exp["dp_budget"]
        budget["epsilon_spent"] = round(budget["epsilon_spent"] + epsilon_cost, 4)
        budget["remaining"] = round(budget["epsilon"] - budget["epsilon_spent"], 4)
        budget["exhausted"] = budget["remaining"] <= 0.0
        r["status"] = FLRoundStatus.COMPLETED.value
        r["completed_at"] = _now_iso()
    return {
        "id": r["id"],
        "status": r["status"],
        "aggregated_weights": dict(r["aggregated_weights"]),
        "global_metrics": dict(r["global_metrics"]),
        "epsilon_cost": r["epsilon_cost"],
    }


# -----------------------------------------------------------------------------
# Privacy
# -----------------------------------------------------------------------------


@router.get("/experiments/{exp_id}/privacy")
def get_privacy_report(exp_id: str, http_request: Request) -> dict[str, Any]:
    owner: str = http_request.state.user_id
    with _LOCK:
        exp = _require_experiment(exp_id, owner)
        rounds_completed = sum(
            1
            for r in _rounds.values()
            if r["experiment_id"] == exp_id and r["status"] == FLRoundStatus.COMPLETED.value
        )
    budget = exp["dp_budget"]
    return {
        "experiment_id": exp_id,
        "epsilon_total": budget["epsilon"],
        "epsilon_spent": budget["epsilon_spent"],
        "epsilon_remaining": budget["remaining"],
        "delta": budget["delta"],
        "exhausted": budget["exhausted"],
        "rounds_completed": rounds_completed,
        "privacy_mechanism": exp["privacy_mechanism"],
    }


@router.post("/private-stats")
def compute_private_stats(request: PrivateStatsRequest) -> dict[str, Any]:
    mechanism = _parse_enum(request.mechanism, PrivacyMechanism, "mechanism")
    values = request.values
    n = len(values)
    mean = sum(values) / n
    variance = sum((v - mean) ** 2 for v in values) / n
    std = math.sqrt(variance)
    return {
        "n": n,
        "mean": round(mean, 6),
        "std": round(std, 6),
        "min": min(values),
        "max": max(values),
        "epsilon": request.epsilon,
        "mechanism": mechanism.value,
    }


# -----------------------------------------------------------------------------
# Training history
# -----------------------------------------------------------------------------


@router.get("/experiments/{exp_id}/history")
def get_training_history(exp_id: str, http_request: Request) -> dict[str, Any]:
    owner: str = http_request.state.user_id
    with _LOCK:
        _require_experiment(exp_id, owner)
        rounds = sorted(
            (
                {
                    "round_id": r["id"],
                    "round_number": r["round_number"],
                    "status": r["status"],
                    "global_metrics": dict(r["global_metrics"]),
                    "epsilon_cost": r["epsilon_cost"],
                }
                for r in _rounds.values()
                if r["experiment_id"] == exp_id
            ),
            key=lambda x: x["round_number"],
        )
    return {"history": rounds}
