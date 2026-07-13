# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Federated Coordinator
"""Federated learning coordinator.

Participants, experiments, training rounds, DP budgets, aggregation.
"""

from __future__ import annotations

import math
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class AggregationStrategy(StrEnum):
    FED_AVG = "fed_avg"
    WEIGHTED_AVG = "weighted_avg"
    FED_PROX = "fed_prox"


class PrivacyMechanism(StrEnum):
    GAUSSIAN = "gaussian"
    LAPLACE = "laplace"


class FLRoundStatus(StrEnum):
    PENDING = "pending"
    COLLECTING = "collecting"
    AGGREGATING = "aggregating"
    COMPLETED = "completed"
    FAILED = "failed"


class ParticipantStatus(StrEnum):
    ACTIVE = "active"
    INACTIVE = "inactive"
    REVOKED = "revoked"


@dataclass
class DPBudget:
    epsilon_total: float = 10.0
    epsilon_spent: float = 0.0
    delta: float = 1e-5
    mechanism: str = "gaussian"

    @property
    def epsilon_remaining(self) -> float:
        return max(0.0, self.epsilon_total - self.epsilon_spent)

    @property
    def exhausted(self) -> bool:
        return self.epsilon_spent >= self.epsilon_total


@dataclass
class FLParticipant:
    participant_id: str
    user_id: str
    display_name: str
    status: str = "active"
    data_samples: int = 0
    rounds_participated: int = 0
    joined_at: str = ""


@dataclass
class ModelUpdate:
    update_id: str
    round_id: str
    participant_id: str
    weights: list[float] = field(default_factory=list)
    num_samples: int = 0
    loss: float = 0.0
    submitted_at: str = ""


@dataclass
class FLRound:
    round_id: str
    experiment_id: str
    round_number: int
    status: str = "pending"
    participant_ids: list[str] = field(default_factory=list)
    updates: list[ModelUpdate] = field(default_factory=list)
    aggregated_weights: list[float] = field(default_factory=list)
    epsilon_spent: float = 0.0
    started_at: str = ""
    completed_at: str | None = None


@dataclass
class FLExperiment:
    experiment_id: str
    name: str
    description: str = ""
    aggregation: str = "fed_avg"
    privacy_mechanism: str = "gaussian"
    dp_budget: DPBudget = field(default_factory=DPBudget)
    min_participants: int = 2
    rounds_completed: int = 0
    round_ids: list[str] = field(default_factory=list)
    participant_ids: list[str] = field(default_factory=list)
    created_at: str = ""


@dataclass
class PrivacyReport:
    experiment_id: str
    epsilon_total: float
    epsilon_spent: float
    epsilon_remaining: float
    delta: float
    mechanism: str
    rounds_completed: int
    exhausted: bool


def _add_noise(
    weights: list[float], epsilon: float, delta: float, mechanism: str
) -> tuple[list[float], float]:
    """Apply DP noise; return (noised_weights, epsilon_spent_this_round)."""
    if epsilon <= 0:
        return weights, 0.0
    # Sensitivity fixed at 1.0 for normalized weight diffs
    sensitivity = 1.0
    if mechanism == "gaussian":
        sigma = sensitivity * math.sqrt(2 * math.log(1.25 / delta)) / epsilon
        import random

        noised = [w + random.gauss(0, sigma) for w in weights]
    else:
        scale = sensitivity / epsilon
        import random

        noised = [
            w + (random.expovariate(1 / scale) - random.expovariate(1 / scale)) for w in weights
        ]
    return noised, epsilon


class FederatedCoordinator:
    """In-memory FL coordinator: participants, experiments, DP-noised round aggregation."""

    def __init__(self) -> None:
        self._participants: dict[str, FLParticipant] = {}
        self._experiments: dict[str, FLExperiment] = {}
        self._rounds: dict[str, FLRound] = {}

    # --- Participants ---

    def register_participant(
        self, user_id: str, display_name: str, data_samples: int = 0
    ) -> FLParticipant:
        pid = uuid.uuid4().hex[:12]
        p = FLParticipant(
            pid, user_id, display_name, "active", data_samples, 0, datetime.now(UTC).isoformat()
        )
        self._participants[pid] = p
        return p

    def get_participant(self, participant_id: str) -> dict[str, Any] | None:
        p = self._participants.get(participant_id)
        return asdict(p) if p else None

    def list_participants(self, status: str | None = None) -> list[dict[str, Any]]:
        out = list(self._participants.values())
        if status:
            out = [p for p in out if p.status == status]
        return [asdict(p) for p in out]

    def revoke_participant(self, participant_id: str) -> bool:
        p = self._participants.get(participant_id)
        if not p:
            return False
        p.status = "revoked"
        return True

    # --- Experiments ---

    def create_experiment(
        self,
        name: str,
        description: str = "",
        aggregation: str = "fed_avg",
        privacy_mechanism: str = "gaussian",
        epsilon_total: float = 10.0,
        delta: float = 1e-5,
        min_participants: int = 2,
    ) -> FLExperiment:
        eid = uuid.uuid4().hex[:12]
        budget = DPBudget(epsilon_total=epsilon_total, delta=delta, mechanism=privacy_mechanism)
        exp = FLExperiment(
            experiment_id=eid,
            name=name,
            description=description,
            aggregation=aggregation,
            privacy_mechanism=privacy_mechanism,
            dp_budget=budget,
            min_participants=min_participants,
            created_at=datetime.now(UTC).isoformat(),
        )
        self._experiments[eid] = exp
        return exp

    def get_experiment(self, experiment_id: str) -> dict[str, Any] | None:
        e = self._experiments.get(experiment_id)
        return asdict(e) if e else None

    def list_experiments(self) -> list[dict[str, Any]]:
        return [asdict(e) for e in self._experiments.values()]

    def join_experiment(self, experiment_id: str, participant_id: str) -> bool:
        exp = self._experiments.get(experiment_id)
        part = self._participants.get(participant_id)
        if not exp or not part or part.status != "active":
            return False
        if participant_id not in exp.participant_ids:
            exp.participant_ids.append(participant_id)
        return True

    # --- Rounds ---

    def start_round(self, experiment_id: str) -> FLRound | None:
        exp = self._experiments.get(experiment_id)
        if not exp:
            return None
        if exp.dp_budget.exhausted:
            return None
        if len(exp.participant_ids) < exp.min_participants:
            return None
        rid = uuid.uuid4().hex[:12]
        rnd = FLRound(
            round_id=rid,
            experiment_id=experiment_id,
            round_number=exp.rounds_completed + 1,
            status="collecting",
            participant_ids=list(exp.participant_ids),
            started_at=datetime.now(UTC).isoformat(),
        )
        self._rounds[rid] = rnd
        exp.round_ids.append(rid)
        return rnd

    def submit_update(
        self,
        round_id: str,
        participant_id: str,
        weights: list[float],
        num_samples: int = 1,
        loss: float = 0.0,
    ) -> ModelUpdate | None:
        rnd = self._rounds.get(round_id)
        if not rnd or rnd.status != "collecting":
            return None
        if participant_id not in rnd.participant_ids:
            return None
        uid = uuid.uuid4().hex[:12]
        update = ModelUpdate(
            uid, round_id, participant_id, weights, num_samples, loss, datetime.now(UTC).isoformat()
        )
        rnd.updates.append(update)
        part = self._participants.get(participant_id)
        if part:
            part.rounds_participated += 1
        return update

    def aggregate_round(self, round_id: str) -> FLRound | None:
        rnd = self._rounds.get(round_id)
        if not rnd or not rnd.updates:
            return None
        exp = self._experiments.get(rnd.experiment_id)
        if not exp:
            return None

        rnd.status = "aggregating"
        aggregated = self._aggregate(rnd.updates, exp.aggregation)

        noised, eps_spent = _add_noise(
            aggregated, exp.dp_budget.epsilon_remaining, exp.dp_budget.delta, exp.privacy_mechanism
        )
        exp.dp_budget.epsilon_spent += eps_spent
        rnd.epsilon_spent = eps_spent

        rnd.aggregated_weights = noised
        rnd.status = "completed"
        rnd.completed_at = datetime.now(UTC).isoformat()
        exp.rounds_completed += 1
        return rnd

    @staticmethod
    def _aggregate(updates: list[ModelUpdate], strategy: str) -> list[float]:
        if not updates:
            return []
        dim = len(updates[0].weights)
        if strategy == "fed_avg":
            avg = [0.0] * dim
            for u in updates:
                for i in range(min(dim, len(u.weights))):
                    avg[i] += u.weights[i]
            return [v / len(updates) for v in avg]
        if strategy == "weighted_avg":
            total_samples = sum(u.num_samples for u in updates) or 1
            avg = [0.0] * dim
            for u in updates:
                w = u.num_samples / total_samples
                for i in range(min(dim, len(u.weights))):
                    avg[i] += u.weights[i] * w
            return avg
        # fed_prox: same as fed_avg (proximal term applied at client)
        avg = [0.0] * dim
        for u in updates:
            for i in range(min(dim, len(u.weights))):
                avg[i] += u.weights[i]
        return [v / len(updates) for v in avg]

    def get_round(self, round_id: str) -> dict[str, Any] | None:
        r = self._rounds.get(round_id)
        return asdict(r) if r else None

    def training_history(self, experiment_id: str) -> list[dict[str, Any]]:
        exp = self._experiments.get(experiment_id)
        if not exp:
            return []
        return [asdict(self._rounds[rid]) for rid in exp.round_ids if rid in self._rounds]

    # --- Privacy ---

    def privacy_report(self, experiment_id: str) -> dict[str, Any] | None:
        exp = self._experiments.get(experiment_id)
        if not exp:
            return None
        b = exp.dp_budget
        report = PrivacyReport(
            experiment_id=experiment_id,
            epsilon_total=b.epsilon_total,
            epsilon_spent=b.epsilon_spent,
            epsilon_remaining=b.epsilon_remaining,
            delta=b.delta,
            mechanism=exp.privacy_mechanism,
            rounds_completed=exp.rounds_completed,
            exhausted=b.exhausted,
        )
        return asdict(report)

    def compute_private_statistic(
        self, values: list[float], epsilon: float = 1.0, mechanism: str = "gaussian"
    ) -> dict[str, Any]:
        """Compute mean with DP noise applied."""
        if not values:
            return {"mean": 0.0, "noised_mean": 0.0, "epsilon": epsilon, "n": 0}
        raw_mean = sum(values) / len(values)
        noised, _ = _add_noise([raw_mean], epsilon, 1e-5, mechanism)
        return {
            "mean": round(raw_mean, 6),
            "noised_mean": round(noised[0], 6),
            "epsilon": epsilon,
            "n": len(values),
        }
