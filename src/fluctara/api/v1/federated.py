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
from collections.abc import Iterator
from contextlib import contextmanager
from statistics import mean
from typing import Annotated, Any, Literal, Protocol

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.orm import Session

from fluctara import dp
from fluctara.api.v1.deps import get_current_user_id, require_operator
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.db.deps import get_db
from fluctara.federated.aggregation import aggregate_protocol_updates
from fluctara.federated.refusals import FederatedRefusal, FederatedUpdateShapeError


class _Registry(Protocol):
    """Deployment operations used by the router without importing the storage backend."""

    def create_participant(
        self, user_id: str, display_name: str, data_samples: int
    ) -> dict[str, Any]:
        """Register a participant, recording the registering account."""
        ...

    def get_participant(self, pid: str) -> dict[str, Any] | None:
        """Return one participant of the shared roster, or ``None``."""

    def list_participants(self) -> list[dict[str, Any]]:
        """Return the full federation roster in registration order."""
        ...

    def revoke_participant(self, pid: str) -> dict[str, Any] | None:
        """Mark a participant revoked. ``None`` when the id is unknown."""

    def active_participant_count(self) -> int:
        """Return number of non-revoked participants across the federation."""
        ...

    def create_experiment(self, name: str, min_participants: int) -> dict[str, Any]:
        """Create an experiment shell (no rounds, no participants yet)."""
        ...

    def get_experiment(self, eid: str) -> dict[str, Any] | None:
        """Return one experiment, or ``None``."""

    def list_experiments(self) -> list[dict[str, Any]]:
        """All experiments in creation order."""
        ...

    def join_experiment(self, eid: str, participant_id: str) -> dict[str, Any] | None:
        """Append a participant to an experiment's member list."""

    def start_round(self, eid: str) -> dict[str, Any] | None:
        """Open a round on an experiment. ``None`` when the experiment is unknown."""

    def get_round(self, rid: str) -> dict[str, Any] | None:
        """Return one round, or ``None``."""

    def submit_update(
        self, rid: str, participant_id: str, weights: list[float], num_samples: int
    ) -> dict[str, Any] | None:
        """Append a weight submission to a round. ``None`` when it is unknown."""

    def aggregate_round(self, rid: str) -> dict[str, Any] | None:
        """Aggregate a round's submissions with sample-weighted FedAvg."""

    def rounds_by_ids(self, round_ids: list[str]) -> list[dict[str, Any]]:
        """Return the rounds among ``round_ids`` that exist, in the given order."""
        ...


router = APIRouter(prefix="/api/v1/federated", tags=["federated"])


def _registry(db: Session = Depends(get_db)) -> _Registry:
    """Request-scoped ORM-backed federation registry (import deferred)."""
    from fluctara.federated.orm_registry import ORMFederatedRegistry

    return ORMFederatedRegistry(db=db)


# --- Models ---


_Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]

MAX_UPDATES = 1_000
"""Updates in one release."""
MAX_PARAMETERS = 1_000
"""Different parameter names in one release: every update is clipped as a vector of all of them."""


class _FederatedRequest(BaseModel):
    """Use finite JSON numbers and preserve parameter keys exactly."""

    model_config = ConfigDict(strict=True, allow_inf_nan=False)


class LocalUpdate(_FederatedRequest):
    """One participant's named protocol, numeric parameters and EVS score."""

    protocol_id: _Label
    parameters: dict[str, float]
    evs_score: float


class GlobalSyncRequest(_FederatedRequest):
    """A single-protocol batch and the privacy settings for one release."""

    updates: list[LocalUpdate] = Field(..., max_length=MAX_UPDATES)
    epsilon: float = Field(1.0, gt=0.0)
    delta: float = Field(1e-5, gt=0.0, lt=1.0)
    clip_norm: float = Field(1.0, gt=0.0)
    mechanism: Literal["laplace", "gaussian"] = "laplace"


class ParticipantCreate(_FederatedRequest):
    """An operator-provided node label and its nonnegative local sample count."""

    display_name: _Label
    data_samples: int = Field(0, ge=0, lt=2**63)


class ExperimentCreate(_FederatedRequest):
    """A named experiment requiring at least one active participant."""

    name: _Label
    min_participants: int = Field(2, ge=1, lt=2**63)


class RoundSubmit(_FederatedRequest):
    """One active member's weights and nonnegative sample count for FedAvg."""

    participant_id: _Label
    weights: list[float]
    num_samples: int = Field(0, ge=0, lt=2**63)


class PrivateStatRequest(_FederatedRequest):
    """Values, clipping interval and privacy settings for a single noised mean."""

    values: list[float]
    epsilon: float = Field(1.0, gt=0.0)
    delta: float = Field(1e-5, gt=0.0, lt=1.0)
    mechanism: Literal["laplace", "gaussian"] = "laplace"
    lower: float = 0.0
    upper: float = 1.0


# --- Aggregate (Rust-backed with Python floor) ---


@router.post("/aggregate")
def aggregate_updates(
    req: GlobalSyncRequest, user_id: str = Depends(get_current_user_id)
) -> JSONResponse:
    """Aggregate local protocol updates into one differentially private release.

    DP-FedAvg: clip each update to ``clip_norm``, average uniformly, add
    noise calibrated to the requested mechanism (Laplace ε-DP or analytic
    Gaussian (ε, δ)-DP). Rust engine when built, identical Python floor
    otherwise.
    """
    if len({update.protocol_id for update in req.updates}) > 1:
        raise HTTPException(422, "Updates must refer to one protocol")
    if len({name for update in req.updates for name in update.parameters}) > MAX_PARAMETERS:
        raise HTTPException(422, f"Updates may name at most {MAX_PARAMETERS} different parameters")
    if req.mechanism == "laplace" and req.updates:
        sensitivity = (2 * req.clip_norm + 1) / len(req.updates)
        if not math.isfinite(sensitivity / req.epsilon):
            raise HTTPException(400, "Noise scale is outside the supported range")
    if req.updates:
        require_biometric_choice(user_id)
    with _release_errors():
        result = aggregate_protocol_updates(
            [u.model_dump() for u in req.updates],
            epsilon=req.epsilon,
            delta=req.delta,
            clip_norm=req.clip_norm,
            mechanism=req.mechanism,
        )
        if result is None:
            raise HTTPException(400, "Nothing to aggregate")
        return JSONResponse(
            {
                "protocol_id": result["protocol_id"],
                "parameters": result["parameters"],
                "avg_evs": result["evs_score"],
                "mechanism": req.mechanism,
                "epsilon": req.epsilon,
            }
        )


@router.get("/status", dependencies=[Depends(require_operator)])
def get_federated_status(store: _Registry = Depends(_registry)) -> Any:
    """Report the active federation roster count to an authorised operator."""
    return {
        "algorithm": "FedAvg",
        "dp_mechanisms": ["laplace", "gaussian"],
        "active_nodes": store.active_participant_count(),
    }


# --- Participants ---


@router.post("/participants", dependencies=[Depends(require_operator)])
def create_participant(
    req: ParticipantCreate,
    user_id: str = Depends(get_current_user_id),
    store: _Registry = Depends(_registry),
) -> Any:
    """Register a participant with the authenticated operator as provenance."""
    return store.create_participant(user_id, req.display_name, req.data_samples)


@router.get("/participants", dependencies=[Depends(require_operator)])
def list_participants(store: _Registry = Depends(_registry)) -> Any:
    """Return the deployment federation roster to an authorised operator."""
    return {"participants": store.list_participants()}


@router.get("/participants/{pid}", dependencies=[Depends(require_operator)])
def get_participant(pid: str, store: _Registry = Depends(_registry)) -> Any:
    """Read one federation participant after operator authorisation."""
    participant = store.get_participant(pid)
    if participant is None:
        raise HTTPException(404, "Participant not found")
    return participant


@router.post("/participants/{pid}/revoke", dependencies=[Depends(require_operator)])
def revoke_participant(pid: str, store: _Registry = Depends(_registry)) -> Any:
    """Revoke a participant after deployment operator authorisation."""
    if store.revoke_participant(pid) is None:
        raise HTTPException(404, "Participant not found")
    return {"revoked": True, "participant_id": pid}


# --- Experiments ---


@router.post("/experiments", dependencies=[Depends(require_operator)])
def create_experiment(req: ExperimentCreate, store: _Registry = Depends(_registry)) -> Any:
    """Create a shared federation experiment as an authorised operator."""
    return store.create_experiment(req.name, req.min_participants)


@router.get("/experiments", dependencies=[Depends(require_operator)])
def list_experiments(store: _Registry = Depends(_registry)) -> Any:
    """List the shared experiment registry after operator authorisation."""
    return {"experiments": store.list_experiments()}


@router.get("/experiments/{eid}", dependencies=[Depends(require_operator)])
def get_experiment(eid: str, store: _Registry = Depends(_registry)) -> Any:
    """Read one shared experiment after operator authorisation."""
    experiment = store.get_experiment(eid)
    if experiment is None:
        raise HTTPException(404, "Experiment not found")
    return experiment


@router.post("/experiments/{eid}/join", dependencies=[Depends(require_operator)])
def join_experiment(
    eid: str,
    participant_id: str = Query(...),
    store: _Registry = Depends(_registry),
) -> Any:
    """Enroll an existing participant in an existing shared experiment."""
    try:
        joined = store.join_experiment(eid, participant_id)
    except FederatedRefusal as exc:
        raise HTTPException(409, str(exc)) from None
    if joined is None:
        if store.get_participant(participant_id) is None:
            raise HTTPException(404, "Participant not found")
        raise HTTPException(404, "Experiment not found")
    return {"joined": True, "experiment_id": eid}


@router.post("/experiments/{eid}/rounds/start", dependencies=[Depends(require_operator)])
def start_round(eid: str, store: _Registry = Depends(_registry)) -> Any:
    """Start an experiment round after deployment operator authorisation."""
    try:
        rnd = store.start_round(eid)
    except FederatedRefusal as exc:
        raise HTTPException(409, str(exc)) from None
    if rnd is None:
        raise HTTPException(404, "Experiment not found")
    return rnd


@router.post("/rounds/{rid}/submit", dependencies=[Depends(require_operator)])
def submit_update(rid: str, req: RoundSubmit, store: _Registry = Depends(_registry)) -> Any:
    """Record a participant update after deployment operator authorisation."""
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
def aggregate_round(rid: str, store: _Registry = Depends(_registry)) -> Any:
    """Aggregate the shared round after deployment operator authorisation."""
    try:
        rnd = store.aggregate_round(rid)
    except FederatedRefusal as exc:
        raise HTTPException(409, str(exc)) from None
    if rnd is None:
        if store.get_round(rid) is None:
            raise HTTPException(404, "Round not found")
        raise HTTPException(400, "No submissions to aggregate")
    return {"round_id": rid, "global_weights": rnd["global_weights"]}


@router.get("/rounds/{rid}", dependencies=[Depends(require_operator)])
def get_round(rid: str, store: _Registry = Depends(_registry)) -> Any:
    """Read the shared round after deployment operator authorisation."""
    rnd = store.get_round(rid)
    if rnd is None:
        raise HTTPException(404, "Round not found")
    return rnd


@router.get("/experiments/{eid}/history", dependencies=[Depends(require_operator)])
def get_experiment_history(eid: str, store: _Registry = Depends(_registry)) -> Any:
    """Read the shared experiment history after operator authorisation."""
    experiment = store.get_experiment(eid)
    if experiment is None:
        raise HTTPException(404, "Experiment not found")
    return {"experiment_id": eid, "rounds": store.rounds_by_ids(experiment["rounds"])}


@router.get("/experiments/{eid}/privacy", dependencies=[Depends(require_operator)])
def get_privacy_report(eid: str, store: _Registry = Depends(_registry)) -> Any:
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
def private_statistic(
    req: PrivateStatRequest, user_id: str = Depends(get_current_user_id)
) -> JSONResponse:
    """Differentially private mean of the submitted values.

    Values are clamped to ``[lower, upper]`` — a DP mean over unbounded
    values has no finite sensitivity — and the release is noised with the
    requested mechanism at sensitivity ``(upper − lower)/n`` (replace-one
    adjacency). Only the noised mean is returned. The values may be readings,
    so the ``PUR-BIOMETRIC`` choice is checked first.
    """
    require_biometric_choice(user_id)
    if not req.values:
        raise HTTPException(400, "Empty values")
    if req.lower >= req.upper:
        raise HTTPException(400, "Bounds must be finite with lower < upper")
    n = len(req.values)
    sensitivity = (req.upper - req.lower) / n
    with _release_errors():
        if req.mechanism == "laplace":
            noise = dp.sample_laplace(dp.laplace_scale(req.epsilon, sensitivity))
        else:
            sigma = dp.analytic_gaussian_sigma(req.epsilon, req.delta, sensitivity)
            noise = dp.add_gaussian_noise([0.0], sigma)[0]
        clamped_mean = mean(min(max(v, req.lower), req.upper) for v in req.values)
        return JSONResponse(
            {
                "mean": clamped_mean + noise,
                "epsilon": req.epsilon,
                "n": n,
                "mechanism": req.mechanism,
                "sensitivity": sensitivity,
            }
        )


@contextmanager
def _release_errors() -> Iterator[None]:
    """Refuse unrepresentable calibration or JSON output before sending a release."""
    try:
        yield
    except ValueError, ArithmeticError:
        raise HTTPException(400, "The release is outside the supported range") from None
