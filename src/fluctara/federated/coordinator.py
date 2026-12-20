# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Federated Coordinator
"""Federated learning coordinator.

Participants, experiments, training rounds, DP budgets, aggregation.

Differential privacy contract: each round releases the **uniform mean of
norm-clipped updates** with noise calibrated on ``fluctara.dp`` (Laplace for
pure ε-DP, the analytic Gaussian mechanism of Balle & Wang 2018 for
(ε, δ)-DP). Client-supplied sample counts must not weight a DP release — an
unbounded weight destroys the finite-sensitivity contract — so the requested
aggregation strategy is recorded as metadata while every DP round releases
the uniform clipped mean (McMahan et al. 2018, DP-FedAvg). Rounds spend
``epsilon_per_round`` from the experiment budget and compose sequentially
(Dwork & Roth 2014, Theorem 3.16: ε's and δ's add across rounds).
"""

from __future__ import annotations

import math
import random
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from fluctara import dp


class AggregationStrategy(StrEnum):
    """Supported federated aggregation strategy metadata labels."""

    FED_AVG = "fed_avg"
    WEIGHTED_AVG = "weighted_avg"
    FED_PROX = "fed_prox"


class PrivacyMechanism(StrEnum):
    """Differential-privacy noise mechanisms supported by the coordinator."""

    GAUSSIAN = "gaussian"
    LAPLACE = "laplace"


class FLRoundStatus(StrEnum):
    """Lifecycle states of a federated training round."""

    PENDING = "pending"
    COLLECTING = "collecting"
    AGGREGATING = "aggregating"
    COMPLETED = "completed"
    FAILED = "failed"


class ParticipantStatus(StrEnum):
    """Membership states of a registered federated participant."""

    ACTIVE = "active"
    INACTIVE = "inactive"
    REVOKED = "revoked"


@dataclass
class DPBudget:
    """Differential-privacy budget accounting for a federated experiment."""

    epsilon_total: float = 10.0
    epsilon_spent: float = 0.0
    epsilon_per_round: float = 1.0
    delta: float = 1e-5
    mechanism: str = "gaussian"
    #: Composed δ of the released Gaussian rounds (basic composition: δ per round).
    delta_spent: float = 0.0

    @property
    def epsilon_remaining(self) -> float:
        """Return non-negative remaining epsilon budget."""
        return max(0.0, self.epsilon_total - self.epsilon_spent)

    @property
    def exhausted(self) -> bool:
        """Return whether the cumulative epsilon budget has been exhausted."""
        return self.epsilon_spent >= self.epsilon_total


@dataclass
class FLParticipant:
    """Registered participant node in the in-memory federated coordinator."""

    participant_id: str
    user_id: str
    display_name: str
    status: str = "active"
    data_samples: int = 0
    rounds_participated: int = 0
    joined_at: str = ""


@dataclass
class ModelUpdate:
    """Single participant weight submission for one federated round."""

    update_id: str
    round_id: str
    participant_id: str
    weights: list[float] = field(default_factory=list)
    num_samples: int = 0
    loss: float = 0.0
    submitted_at: str = ""


@dataclass
class FLRound:
    """Federated training round tracking roster, updates, and released aggregate."""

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
    """Federated experiment configuration, membership, and privacy budget state."""

    experiment_id: str
    name: str
    description: str = ""
    aggregation: str = "fed_avg"
    privacy_mechanism: str = "gaussian"
    dp_budget: DPBudget = field(default_factory=DPBudget)
    clip_norm: float = 1.0
    min_participants: int = 2
    rounds_completed: int = 0
    round_ids: list[str] = field(default_factory=list)
    participant_ids: list[str] = field(default_factory=list)
    created_at: str = ""


@dataclass
class PrivacyReport:
    """Snapshot of an experiment's privacy parameters and cumulative spend."""

    experiment_id: str
    epsilon_total: float
    epsilon_spent: float
    epsilon_remaining: float
    epsilon_per_round: float
    delta: float
    clip_norm: float
    mechanism: str
    rounds_completed: int
    exhausted: bool
    delta_spent: float = 0.0


class FederatedCoordinator:
    """In-memory FL coordinator: participants, experiments, DP-noised round aggregation."""

    def __init__(self, rng: random.Random | None = None) -> None:
        """Initialise an empty coordinator with an optional deterministic RNG.

        Parameters
        ----------
        rng : random.Random | None
            Explicit generator for deterministic tests. When ``None``, each DP
            release uses the primitives' OS-backed randomness.
        """
        self._participants: dict[str, FLParticipant] = {}
        self._experiments: dict[str, FLExperiment] = {}
        self._rounds: dict[str, FLRound] = {}
        self._rng = rng

    # --- Participants ---

    def register_participant(
        self, user_id: str, display_name: str, data_samples: int = 0
    ) -> FLParticipant:
        """Register an active participant node and return the created record."""
        pid = uuid.uuid4().hex[:12]
        p = FLParticipant(
            pid, user_id, display_name, "active", data_samples, 0, datetime.now(UTC).isoformat()
        )
        self._participants[pid] = p
        return p

    def get_participant(self, participant_id: str) -> dict[str, Any] | None:
        """Return a copy of one participant record, or ``None`` if unknown."""
        p = self._participants.get(participant_id)
        return asdict(p) if p else None

    def list_participants(self, status: str | None = None) -> list[dict[str, Any]]:
        """Return copies of registered participants, optionally filtered by status."""
        out = list(self._participants.values())
        if status:
            out = [p for p in out if p.status == status]
        return [asdict(p) for p in out]

    def revoke_participant(self, participant_id: str) -> bool:
        """Mark a participant revoked and return ``False`` if unknown."""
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
        epsilon_per_round: float = 1.0,
        delta: float = 1e-5,
        clip_norm: float = 1.0,
        min_participants: int = 2,
    ) -> FLExperiment:
        """Create an experiment with a validated differential-privacy contract.

        Parameters
        ----------
        name : str
            Name used to identify the requested resource.
        description : str
            Human-readable description of the record.
        aggregation : str
            Rule for combining participant updates.
        privacy_mechanism : str
            Method used to protect participant updates.
        epsilon_total : float
            Total privacy budget for the experiment.
        epsilon_per_round : float
            Privacy budget allocated to one aggregation round.
        delta : float
            Failure probability in the privacy budget.
        clip_norm : float
            Bound on the norm of a participant update.
        min_participants : int
            Minimum cohort size for aggregation.

        Returns
        -------
        FLExperiment
            Experiment with its privacy and aggregation settings.

        Raises
        ------
        ValueError
            If the privacy mechanism is unknown or a privacy parameter is
            outside its domain.
        """
        if privacy_mechanism not in (PrivacyMechanism.GAUSSIAN, PrivacyMechanism.LAPLACE):
            raise ValueError("privacy_mechanism must be 'gaussian' or 'laplace'")
        if not (math.isfinite(epsilon_total) and epsilon_total > 0.0):
            raise ValueError("epsilon_total must be finite and positive")
        if not (math.isfinite(epsilon_per_round) and epsilon_per_round > 0.0):
            raise ValueError("epsilon_per_round must be finite and positive")
        if not (0.0 < delta < 1.0):
            raise ValueError("delta must lie in (0, 1)")
        if not (math.isfinite(clip_norm) and clip_norm > 0.0):
            raise ValueError("clip_norm must be finite and positive")
        eid = uuid.uuid4().hex[:12]
        budget = DPBudget(
            epsilon_total=epsilon_total,
            epsilon_per_round=epsilon_per_round,
            delta=delta,
            mechanism=privacy_mechanism,
        )
        exp = FLExperiment(
            experiment_id=eid,
            name=name,
            description=description,
            aggregation=aggregation,
            privacy_mechanism=privacy_mechanism,
            dp_budget=budget,
            clip_norm=clip_norm,
            min_participants=min_participants,
            created_at=datetime.now(UTC).isoformat(),
        )
        self._experiments[eid] = exp
        return exp

    def get_experiment(self, experiment_id: str) -> dict[str, Any] | None:
        """Return a copy of one experiment record, or ``None`` if unknown."""
        e = self._experiments.get(experiment_id)
        return asdict(e) if e else None

    def list_experiments(self) -> list[dict[str, Any]]:
        """Return copies of all registered experiments."""
        return [asdict(e) for e in self._experiments.values()]

    def join_experiment(self, experiment_id: str, participant_id: str) -> bool:
        """Enrol an active participant in an experiment idempotently."""
        exp = self._experiments.get(experiment_id)
        part = self._participants.get(participant_id)
        if not exp or not part or part.status != "active":
            return False
        if participant_id not in exp.participant_ids:
            exp.participant_ids.append(participant_id)
        return True

    # --- Rounds ---

    def start_round(self, experiment_id: str) -> FLRound | None:
        """Open a collecting round when the budget is unexhausted and quorum is active."""
        exp = self._experiments.get(experiment_id)
        if not exp:
            return None
        if exp.dp_budget.exhausted:
            return None
        active = [pid for pid in exp.participant_ids if self._is_active(pid)]
        if len(active) < exp.min_participants:
            return None
        rid = uuid.uuid4().hex[:12]
        rnd = FLRound(
            round_id=rid,
            experiment_id=experiment_id,
            round_number=exp.rounds_completed + 1,
            status="collecting",
            participant_ids=active,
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
        """Record one update from an active enrolled participant, or return ``None``."""
        rnd = self._rounds.get(round_id)
        if not rnd or rnd.status != "collecting":
            return None
        if participant_id not in rnd.participant_ids or not self._is_active(participant_id):
            return None
        if any(u.participant_id == participant_id for u in rnd.updates):
            return None
        uid = uuid.uuid4().hex[:12]
        update = ModelUpdate(
            uid, round_id, participant_id, weights, num_samples, loss, datetime.now(UTC).isoformat()
        )
        rnd.updates.append(update)
        self._participants[participant_id].rounds_participated += 1
        return update

    def aggregate_round(self, round_id: str) -> FLRound | None:
        """Release the round's differentially private aggregate.

        Every DP round releases the uniform mean of norm-clipped updates
        (DP-FedAvg; the recorded ``aggregation`` strategy is metadata — a
        sample-weighted mean with client-supplied counts has no finite
        sensitivity). The round spends ``min(epsilon_per_round,
        epsilon_remaining)``; an exhausted budget refuses the release.

        Updates of participants revoked since they submitted are left out, and
        the release is refused while fewer than ``min_participants`` updates
        remain, so a round never publishes an aggregate of too few people.
        """
        rnd = self._rounds.get(round_id)
        if not rnd or rnd.status != "collecting":
            return None
        exp = self._experiments.get(rnd.experiment_id)
        if not exp:
            return None
        if exp.dp_budget.exhausted:
            return None
        updates = [u for u in rnd.updates if self._is_active(u.participant_id)]
        if not updates or len(updates) < exp.min_participants:
            return None
        eps = min(exp.dp_budget.epsilon_per_round, exp.dp_budget.epsilon_remaining)

        rnd.status = "aggregating"
        mean = self._clipped_uniform_mean(updates, exp.clip_norm, exp.privacy_mechanism)

        # Replace-one adjacency: swapping one clipped update moves the mean
        # by at most 2C/n in the clipping norm.
        sensitivity = 2.0 * exp.clip_norm / len(updates)
        if exp.privacy_mechanism == PrivacyMechanism.LAPLACE:
            scale = dp.laplace_scale(eps, sensitivity)
            noised = dp.add_laplace_noise(mean, scale, self._rng)
        else:
            sigma = dp.analytic_gaussian_sigma(eps, exp.dp_budget.delta, sensitivity)
            noised = dp.add_gaussian_noise(mean, sigma, self._rng)
            exp.dp_budget.delta_spent += exp.dp_budget.delta

        exp.dp_budget.epsilon_spent += eps
        rnd.epsilon_spent = eps
        rnd.aggregated_weights = noised
        rnd.status = "completed"
        rnd.completed_at = datetime.now(UTC).isoformat()
        exp.rounds_completed += 1
        return rnd

    def _is_active(self, participant_id: str) -> bool:
        participant = self._participants.get(participant_id)
        return participant is not None and participant.status == "active"

    @staticmethod
    def _clipped_uniform_mean(
        updates: list[ModelUpdate], clip_norm: float, mechanism: str
    ) -> list[float]:
        """Uniform mean of norm-clipped update vectors.

        Dimension comes from the first update; a shorter vector contributes
        ``0.0`` beyond its own length. Laplace clips in L1, Gaussian in L2 —
        matching the sensitivity norm of each mechanism.
        """
        if not updates:
            return []
        dim = len(updates[0].weights)
        clip = dp.clip_l1 if mechanism == PrivacyMechanism.LAPLACE else dp.clip_l2
        sums = [0.0] * dim
        for u in updates:
            vec = [u.weights[i] if i < len(u.weights) else 0.0 for i in range(dim)]
            for i, v in enumerate(clip(vec, clip_norm)):
                sums[i] += v
        return [s / len(updates) for s in sums]

    def get_round(self, round_id: str) -> dict[str, Any] | None:
        """Return a copy of one round record, or ``None`` if unknown."""
        r = self._rounds.get(round_id)
        return asdict(r) if r else None

    def training_history(self, experiment_id: str) -> list[dict[str, Any]]:
        """Return copies of all rounds recorded for ``experiment_id``."""
        exp = self._experiments.get(experiment_id)
        if not exp:
            return []
        return [asdict(self._rounds[rid]) for rid in exp.round_ids if rid in self._rounds]

    # --- Privacy ---

    def privacy_report(self, experiment_id: str) -> dict[str, Any] | None:
        """Budget accounting for one experiment.

        ``delta`` is the per-round δ; after ``rounds_completed`` rounds the
        composed guarantee is ``(epsilon_spent, rounds_completed·delta)`` by
        basic sequential composition (Dwork & Roth 2014, Theorem 3.16).
        """
        exp = self._experiments.get(experiment_id)
        if not exp:
            return None
        b = exp.dp_budget
        report = PrivacyReport(
            experiment_id=experiment_id,
            epsilon_total=b.epsilon_total,
            epsilon_spent=b.epsilon_spent,
            epsilon_remaining=b.epsilon_remaining,
            epsilon_per_round=b.epsilon_per_round,
            delta=b.delta,
            clip_norm=exp.clip_norm,
            mechanism=exp.privacy_mechanism,
            rounds_completed=exp.rounds_completed,
            exhausted=b.exhausted,
            delta_spent=b.delta_spent,
        )
        return asdict(report)

    def compute_private_statistic(
        self,
        values: list[float],
        epsilon: float = 1.0,
        mechanism: str = "gaussian",
        lower: float = 0.0,
        upper: float = 1.0,
        delta: float = 1e-5,
    ) -> dict[str, Any]:
        """Release a differentially private mean of ``values``.

        Values are clamped to ``[lower, upper]`` first — a DP mean over
        unbounded values has no finite sensitivity, so the bounds are part of
        the release contract, not an optional nicety. The raw mean is never
        returned (returning it alongside the noised one would void the
        guarantee entirely).

        Parameters
        ----------
        values : list[float]
            Raw observations; non-finite entries are replaced with ``lower``.
        epsilon : float
            Privacy budget for this release; finite and positive.
        mechanism : str
            ``"laplace"`` or ``"gaussian"``.
        lower : float
            Clamp bounds with ``lower < upper``, both finite.
        upper : float
            Clamp bounds with ``lower < upper``, both finite.
        delta : float
            Failure probability in ``(0, 1)``; Gaussian mechanism only
            (reported as ``0.0`` for the pure-ε Laplace release).

        Returns
        -------
        dict[str, Any]
            ``{"noised_mean", "epsilon", "delta", "n", "mechanism",
            "sensitivity", "lower", "upper"}``.

        Raises
        ------
        ValueError
            If a privacy parameter or the bounds are outside their domain.
        """
        if mechanism not in (PrivacyMechanism.GAUSSIAN, PrivacyMechanism.LAPLACE):
            raise ValueError("mechanism must be 'gaussian' or 'laplace'")
        if not (math.isfinite(epsilon) and epsilon > 0.0):
            raise ValueError("epsilon must be finite and positive")
        if not (math.isfinite(lower) and math.isfinite(upper) and lower < upper):
            raise ValueError("bounds must be finite with lower < upper")
        delta_out = delta if mechanism == PrivacyMechanism.GAUSSIAN else 0.0
        base = {
            "epsilon": epsilon,
            "delta": delta_out,
            "mechanism": mechanism,
            "lower": lower,
            "upper": upper,
        }
        if not values:
            return {"noised_mean": 0.0, "n": 0, "sensitivity": 0.0, **base}
        clamped = [min(max(v if math.isfinite(v) else lower, lower), upper) for v in values]
        n = len(clamped)
        mean = sum(clamped) / n
        sensitivity = (upper - lower) / n
        if mechanism == PrivacyMechanism.LAPLACE:
            scale = dp.laplace_scale(epsilon, sensitivity)
            noised = mean + dp.sample_laplace(scale, self._rng)
        else:
            sigma = dp.analytic_gaussian_sigma(epsilon, delta, sensitivity)
            noised = mean + dp.add_gaussian_noise([0.0], sigma, self._rng)[0]
        return {"noised_mean": round(noised, 6), "n": n, "sensitivity": sensitivity, **base}
