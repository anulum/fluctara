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
  root and a **participant** is owned by whoever registered it; a training
  round carries its parent experiment's owner. Ownership lives on the ORM
  ``GenericStore.user_id`` COLUMN (see
  :mod:`fluctara.federated.orm_compat_store`) — never on the records
  themselves and never serialised, so the wire shape is byte-identical to
  the standalone /api/v3/federated contract. Each route that reads or
  mutates an experiment / round / participant resolves ownership through
  the owner-scoped store reads and returns an indistinguishable 404 (or
  the conflated 400 shared with the missing-resource path for drop / add /
  start / submit / aggregate) for a resource the caller does not own, so
  no tenant can read another tenant's model weights, aggregated updates,
  differential-privacy budget, privacy report, or training history, nor
  start / aggregate rounds against it (which would charge the victim's
  epsilon budget — a denial-of-privacy-budget attack — or poison its
  global model). ``/status`` counts are scoped to the caller's own
  resources.

**Persistence:**
- State is ORM-backed (``GenericStore``, engine ``"federated_compat"``):
  every route resolves a request-scoped store behind ``Depends(get_db)``,
  so experiments, budgets and training history survive restarts. The
  former module-global dicts and their RLock are gone; mutations run
  through the store's per-key atomic read-modify-write, and the epsilon
  budget is charged BEFORE a round completes (a failure between the two
  writes overcharges — the fail-safe direction for a privacy budget).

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
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field
from sqlalchemy.orm import Session

from fluctara.db.deps import get_db

if TYPE_CHECKING:
    from fluctara.federated.orm_compat_store import ORMFederatedCompatStore

router = APIRouter(prefix="/api/v3/federated", tags=["federated-learning"])


def _store_dep(db: Session = Depends(get_db)) -> ORMFederatedCompatStore:
    """Request-scoped ORM-backed federated compat store (import deferred)."""
    from fluctara.federated.orm_compat_store import ORMFederatedCompatStore

    return ORMFederatedCompatStore(db=db)


# -----------------------------------------------------------------------------
# Enums — match standalone phase61_federated_privacy.py
# -----------------------------------------------------------------------------


class ParticipantStatus(StrEnum):
    """Lifecycle states of a registered federated learning participant."""

    ACTIVE = "active"
    IDLE = "idle"
    DROPPED = "dropped"


class AggregationStrategy(StrEnum):
    """Supported federated weight aggregation strategies."""

    FED_AVG = "fed_avg"
    FED_PROX = "fed_prox"
    WEIGHTED_AVG = "weighted_avg"


class PrivacyMechanism(StrEnum):
    """Supported differential-privacy noise mechanisms."""

    NONE = "none"
    GAUSSIAN = "gaussian"
    LAPLACE = "laplace"


class FLRoundStatus(StrEnum):
    """Execution states of a federated training round."""

    PENDING = "pending"
    TRAINING = "training"
    AGGREGATING = "aggregating"
    COMPLETED = "completed"
    FAILED = "failed"


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _parse_enum(value: str, enum_cls: type[StrEnum], field_name: str) -> Any:
    try:
        return enum_cls(value)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid {field_name}: {value}") from exc


def _require_participant(store: ORMFederatedCompatStore, pid: str, owner: str) -> dict[str, Any]:
    """Return the participant only when ``owner`` registered it.

    A participant owned by another account is treated exactly like a missing
    one (404 ``Participant not found``) so a caller cannot probe which
    participant ids exist across the federation.
    """
    participant = store.get_participant(owner, pid)
    if participant is None:
        raise HTTPException(404, "Participant not found")
    return participant


def _require_experiment(store: ORMFederatedCompatStore, exp_id: str, owner: str) -> dict[str, Any]:
    """Return the experiment only when ``owner`` created it.

    An experiment owned by another account is indistinguishable from a
    missing one (404 ``Experiment not found``), so its configuration,
    differential-privacy budget, and training history stay confidential.
    """
    exp = store.get_experiment(owner, exp_id)
    if exp is None:
        raise HTTPException(404, "Experiment not found")
    return exp


def _require_round(store: ORMFederatedCompatStore, round_id: str, owner: str) -> dict[str, Any]:
    """Return the round only when ``owner`` owns its parent experiment.

    A round row carries its parent experiment's owner on the owner column,
    so a round of another tenant's experiment is a 404 ``Round not found``.
    """
    r = store.get_round(owner, round_id)
    if r is None:
        raise HTTPException(404, "Round not found")
    return r


# -----------------------------------------------------------------------------
# Request models
# -----------------------------------------------------------------------------


def _reject_bool_float(value: Any) -> Any:
    """Refuse JSON booleans before float parsing."""
    if isinstance(value, bool):
        raise ValueError("Boolean value is not a valid number")
    return value


def _reject_bool_int(value: Any) -> Any:
    """Refuse JSON booleans before integer parsing."""
    if isinstance(value, bool):
        raise ValueError("Boolean value is not a valid integer")
    return value


_NonBoolFloat = Annotated[float, BeforeValidator(_reject_bool_float)]
_NonBoolInt = Annotated[int, BeforeValidator(_reject_bool_int)]


class RegisterParticipantRequest(BaseModel):
    """Request payload for registering a federated learning participant node."""

    node_name: str = Field(..., min_length=1, max_length=200)
    data_size: _NonBoolInt = Field(0, ge=0)


class CreateExperimentRequest(BaseModel):
    """Request payload for creating a tenant-scoped federated experiment."""

    model_config = ConfigDict(allow_inf_nan=False)
    name: str = Field(..., min_length=1, max_length=200)
    model_type: str = Field(..., min_length=1)
    strategy: str = "fed_avg"
    privacy_mechanism: str = "gaussian"
    epsilon: _NonBoolFloat = Field(1.0, gt=0.0, le=100.0)
    delta: _NonBoolFloat = Field(1e-5, gt=0.0, lt=1.0)
    participant_ids: list[str] | None = None


class SubmitUpdateRequest(BaseModel):
    """Request payload for submitting finite participant weight and metric updates."""

    model_config = ConfigDict(allow_inf_nan=False)
    participant_id: str = Field(..., min_length=1)
    weights: dict[str, _NonBoolFloat]
    metrics: dict[str, _NonBoolFloat] | None = None
    data_size: _NonBoolInt = Field(0, ge=0)


class PrivateStatsRequest(BaseModel):
    """Request payload for summary statistics with recorded privacy parameters."""

    model_config = ConfigDict(allow_inf_nan=False)
    values: list[_NonBoolFloat] = Field(..., min_length=1)
    epsilon: _NonBoolFloat = Field(1.0, gt=0.0, le=100.0)
    mechanism: str = "gaussian"


# -----------------------------------------------------------------------------
# Status
# -----------------------------------------------------------------------------


@router.get("/status")
def federated_status(
    http_request: Request,
    store: ORMFederatedCompatStore = Depends(_store_dep),
) -> dict[str, Any]:
    """Return caller-scoped participant, experiment and round counts and capabilities."""
    owner: str = http_request.state.user_id
    return {
        "status": "healthy",
        "engine": "Federated Learning",
        "version": "1.0.0",
        "total_participants": store.participant_count(owner),
        "total_experiments": store.experiment_count(owner),
        "total_rounds": store.round_count(owner),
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
    store: ORMFederatedCompatStore = Depends(_store_dep),
) -> dict[str, Any]:
    """Register a new federated learning participant node owned by the caller."""
    owner: str = http_request.state.user_id
    pid = f"par_{uuid.uuid4().hex[:12]}"
    record = {
        "id": pid,
        "node_name": request.node_name,
        "data_size": request.data_size,
        "status": ParticipantStatus.ACTIVE.value,
        "registered_at": _now_iso(),
    }
    store.register_participant(owner, record)
    return dict(record)


@router.get("/participants")
def list_participants(
    http_request: Request,
    status: str | None = Query(None),
    store: ORMFederatedCompatStore = Depends(_store_dep),
) -> dict[str, Any]:
    """List participants owned by the caller, optionally filtered by lifecycle status."""
    owner: str = http_request.state.user_id
    st = _parse_enum(status, ParticipantStatus, "status").value if status else None
    return {"participants": store.list_participants(owner, status=st)}


@router.get("/participants/{pid}")
def get_participant(
    pid: str,
    http_request: Request,
    store: ORMFederatedCompatStore = Depends(_store_dep),
) -> dict[str, Any]:
    """Return one caller-owned participant by identifier, or 404 if absent."""
    owner: str = http_request.state.user_id
    return dict(_require_participant(store, pid, owner))


@router.post("/participants/{pid}/drop")
def drop_participant(
    pid: str,
    http_request: Request,
    store: ORMFederatedCompatStore = Depends(_store_dep),
) -> dict[str, Any]:
    """Mark an active caller-owned participant as dropped."""
    owner: str = http_request.state.user_id
    # A participant the caller does not own is indistinguishable from a
    # missing or already-dropped one (all the conflated 400), so ownership
    # is not disclosed.
    if not store.drop_participant(owner, pid):
        raise HTTPException(400, "Cannot drop participant")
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
def create_experiment(
    request: CreateExperimentRequest,
    http_request: Request,
    store: ORMFederatedCompatStore = Depends(_store_dep),
) -> dict[str, Any]:
    """Create a caller-owned federated experiment with an initial privacy budget."""
    owner: str = http_request.state.user_id
    strategy = _parse_enum(request.strategy, AggregationStrategy, "strategy")
    mechanism = _parse_enum(request.privacy_mechanism, PrivacyMechanism, "privacy_mechanism")
    record = _build_experiment_record(request, strategy, mechanism)
    # Optional pre-validation: warn but allow unknown participant_ids
    store.create_experiment(owner, record)
    return {"id": record["id"], "name": record["name"]}


@router.get("/experiments")
def list_experiments(
    http_request: Request,
    store: ORMFederatedCompatStore = Depends(_store_dep),
) -> dict[str, Any]:
    """List federated experiments owned by the authenticated caller."""
    owner: str = http_request.state.user_id
    items = [
        {
            "id": e["id"],
            "name": e["name"],
            "model_type": e["model_type"],
            "strategy": e["strategy"],
            "current_round": e["current_round"],
            "participants": len(e["participant_ids"]),
        }
        for e in store.list_experiments(owner)
    ]
    return {"experiments": items}


@router.get("/experiments/{exp_id}")
def get_experiment(
    exp_id: str,
    http_request: Request,
    store: ORMFederatedCompatStore = Depends(_store_dep),
) -> dict[str, Any]:
    """Return configuration, participants and privacy budget for one owned experiment."""
    owner: str = http_request.state.user_id
    exp = _require_experiment(store, exp_id, owner)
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
def add_participant_to_experiment(
    exp_id: str,
    pid: str,
    http_request: Request,
    store: ORMFederatedCompatStore = Depends(_store_dep),
) -> dict[str, Any]:
    """Enrol an active caller-owned participant into a caller-owned experiment."""
    owner: str = http_request.state.user_id
    # Both the experiment and the participant must be the caller's own;
    # any miss conflates to the same 400 as an unknown id, so neither a
    # foreign experiment nor a foreign participant can be probed.
    if not store.add_participant_to_experiment(owner, exp_id, pid):
        raise HTTPException(400, "Cannot add participant")
    return {"added": True}


# -----------------------------------------------------------------------------
# Rounds
# -----------------------------------------------------------------------------


@router.post("/experiments/{exp_id}/rounds")
def start_round(
    exp_id: str,
    http_request: Request,
    store: ORMFederatedCompatStore = Depends(_store_dep),
) -> dict[str, Any]:
    """Start the next training round on an owned experiment if budget remains."""
    owner: str = http_request.state.user_id
    # A foreign experiment conflates to the same 400 as a missing one.
    record = store.start_round(owner, exp_id)
    if record is None:
        raise HTTPException(400, "Cannot start round (experiment missing or budget exhausted)")
    return {
        "id": record["id"],
        "round_number": record["round_number"],
        "status": record["status"],
    }


@router.get("/rounds/{round_id}")
def get_round(
    round_id: str,
    http_request: Request,
    store: ORMFederatedCompatStore = Depends(_store_dep),
) -> dict[str, Any]:
    """Return status, update count, epsilon cost and global metrics for one owned round."""
    owner: str = http_request.state.user_id
    r = _require_round(store, round_id, owner)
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
    round_id: str,
    request: SubmitUpdateRequest,
    http_request: Request,
    store: ORMFederatedCompatStore = Depends(_store_dep),
) -> dict[str, Any]:
    """Submit a finite weight and metric update to an owned training round."""
    owner: str = http_request.state.user_id
    update = {
        "participant_id": request.participant_id,
        "weights": dict(request.weights),
        "metrics": dict(request.metrics or {}),
        "data_size": request.data_size,
        "submitted_at": _now_iso(),
    }
    # A round of a foreign experiment conflates to the same 400 as a missing
    # round, a non-training round, or an unenrolled participant, so no weight
    # update can poison it.
    if not store.submit_update(owner, round_id, update):
        raise HTTPException(400, "Cannot submit update")
    return {"submitted": True}


@router.post("/experiments/{exp_id}/rounds/{round_id}/aggregate")
def aggregate_round(
    exp_id: str,
    round_id: str,
    http_request: Request,
    store: ORMFederatedCompatStore = Depends(_store_dep),
) -> dict[str, Any]:
    """Charge the experiment's privacy budget and aggregate updates for one round."""
    owner: str = http_request.state.user_id
    # The experiment must be the caller's own AND the round must belong to
    # it — this both blocks charging a foreign tenant's epsilon budget and
    # prevents aggregating a round under the wrong experiment. Any miss is
    # the same 400 as no-updates, so nothing is disclosed.
    r = store.charge_and_complete_round(owner, exp_id, round_id)
    if r is None:
        raise HTTPException(400, "Cannot aggregate (missing data or no updates)")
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
def get_privacy_report(
    exp_id: str,
    http_request: Request,
    store: ORMFederatedCompatStore = Depends(_store_dep),
) -> dict[str, Any]:
    """Return epsilon spending, remaining budget and completed rounds for an experiment."""
    owner: str = http_request.state.user_id
    exp = _require_experiment(store, exp_id, owner)
    rounds_completed = sum(
        1
        for r in store.rounds_for_experiment(owner, exp_id)
        if r["status"] == FLRoundStatus.COMPLETED.value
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
    """Return overflow-safe mean, population standard deviation, min and max for ``values``."""
    mechanism = _parse_enum(request.mechanism, PrivacyMechanism, "mechanism")
    values = request.values
    n = len(values)
    mean = math.fsum(v / n for v in values)
    half_diffs = [v * 0.5 - mean * 0.5 for v in values]
    scale = max(abs(d) for d in half_diffs)
    std = (
        0.0
        if scale == 0.0
        else scale * (2.0 * math.sqrt(sum((d / scale) ** 2 for d in half_diffs) / n))
    )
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
def get_training_history(
    exp_id: str,
    http_request: Request,
    store: ORMFederatedCompatStore = Depends(_store_dep),
) -> dict[str, Any]:
    """Return ordered round metrics and epsilon costs for an owned experiment."""
    owner: str = http_request.state.user_id
    _require_experiment(store, exp_id, owner)
    rounds = [
        {
            "round_id": r["id"],
            "round_number": r["round_number"],
            "status": r["status"],
            "global_metrics": dict(r["global_metrics"]),
            "epsilon_cost": r["epsilon_cost"],
        }
        for r in store.rounds_for_experiment(owner, exp_id)
    ]
    return {"history": rounds}
