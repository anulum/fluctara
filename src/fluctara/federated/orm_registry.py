# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Federated Registry
"""Persistent registry behind the ``/api/v1/federated`` surface.

Participants, experiments and training rounds persist in the ORM
``GenericStore`` (engine ``"federated"``); without a database session the
mixin falls back to an in-memory store. The surface is operator-shaped by
contract — the roster and experiments are shared across the federation, so
the router restricts the shared records to authenticated operators.
Owner provenance is still recorded: a participant row carries its
registering account on the ``GenericStore.user_id`` column.

Mutations that used to be bare dict writes run through the mixin's atomic
:meth:`~fluctara.db.persistent.PersistentEngineMixin._mutate`, so two
concurrent joins or update submissions can no longer lose one of the writes.
Round aggregation (sample-weighted FedAvg) computes inside the round's own
mutation, so it always aggregates the submissions that are actually stored.

Membership rules: a revoked participant cannot join, submit, or count in an
aggregate; a joined participant is listed once; a round starts only with at
least ``min_participants`` active members, takes one update per member with one
weight length, and is aggregated once, from at least ``min_participants``
active members' updates. Refusals raise :class:`FederatedRefusal` (state) or
:class:`FederatedUpdateShapeError` (a malformed update).
"""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin
from fluctara.federated.refusals import FederatedRefusal, FederatedUpdateShapeError


def _now_iso() -> str:
    """Timestamp a registry change in UTC."""
    return datetime.now(UTC).isoformat()


class ORMFederatedRegistry(PersistentEngineMixin):
    """Registry for the native federated-learning surface.

    One entity per participant, experiment and round; listings recover
    registration/creation order from the payload timestamps (the store lists
    newest-first). Rounds on this surface aggregate WITHOUT differential
    privacy — the DP releases live on the stateless ``/aggregate`` and
    ``/stats/private`` routes — and the privacy report says so.
    """

    _engine_name = "federated"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Bind an optional SQLAlchemy session, falling back to process memory when absent."""
        self._init_persistent(db)

    # --- Participants ---

    def create_participant(
        self, user_id: str, display_name: str, data_samples: int
    ) -> dict[str, Any]:
        """Register a participant, recording the registering account.

        Parameters
        ----------
        user_id : str
            Account registering the participant (identity is never
            client-asserted); stored on the owner column and in the record.
        display_name : str
            Human-readable node label.
        data_samples : int
            Self-reported local sample count.

        Returns
        -------
        dict[str, Any]
            Registration details for the new participant.

        Raises
        ------
        ValueError
            The submitted sample count is invalid.
        """
        if type(data_samples) is not int or not 0 <= data_samples < 2**63:
            raise ValueError("Invalid sample count")
        pid = uuid.uuid4().hex[:12]
        participant = {
            "participant_id": pid,
            "user_id": user_id,
            "display_name": display_name,
            "data_samples": data_samples,
            "revoked": False,
            "registered_at": _now_iso(),
        }
        self._store("participant", pid, participant, user_id=user_id)
        return participant

    def get_participant(self, pid: str) -> dict[str, Any] | None:
        """Return one participant of the shared roster, or ``None``."""
        return self._load("participant", pid)

    def list_participants(self) -> list[dict[str, Any]]:
        """Return the full federation roster in registration order."""
        rows = self._list_entities("participant", limit=None)
        return sorted(rows, key=lambda p: (p["registered_at"], p["participant_id"]))

    def revoke_participant(self, pid: str) -> dict[str, Any] | None:
        """Mark a participant revoked; ``None`` when the id is unknown."""

        def _revoke(data: dict[str, Any]) -> dict[str, Any]:
            """Keep the revocation on subsequent reads."""
            data["revoked"] = True
            return data

        return self._mutate("participant", pid, _revoke)

    def active_participant_count(self) -> int:
        """Return number of non-revoked participants across the federation."""
        rows = self._list_entities("participant", limit=None)
        return sum(1 for p in rows if not p["revoked"])

    # --- Experiments ---

    def create_experiment(self, name: str, min_participants: int) -> dict[str, Any]:
        """Create an experiment shell (no rounds, no participants yet)."""
        if type(min_participants) is not int or not 1 <= min_participants < 2**63:
            raise ValueError("Invalid participant minimum")
        eid = uuid.uuid4().hex[:12]
        experiment = {
            "experiment_id": eid,
            "name": name,
            "min_participants": min_participants,
            "participants": [],
            "rounds": [],
            "status": "created",
            "created_at": _now_iso(),
        }
        self._store("experiment", eid, experiment)
        return experiment

    def get_experiment(self, eid: str) -> dict[str, Any] | None:
        """Return one experiment, or ``None``."""
        return self._load("experiment", eid)

    def list_experiments(self) -> list[dict[str, Any]]:
        """All experiments in creation order."""
        rows = self._list_entities("experiment", limit=None)
        return sorted(rows, key=lambda e: (e["created_at"], e["experiment_id"]))

    def join_experiment(self, eid: str, participant_id: str) -> dict[str, Any] | None:
        """Append a participant to an experiment's member list.

        Return None when either record is missing. Repeated enrollment
        retains the original join order without duplicating membership.
        """
        participant = self._load("participant", participant_id)
        if participant is None:
            return None
        if participant["revoked"]:
            raise FederatedRefusal("participant is revoked")

        def _append(data: dict[str, Any]) -> dict[str, Any]:
            """Serialize enrollment with concurrent membership changes."""
            if participant_id not in data["participants"]:
                data["participants"].append(participant_id)
            return data

        return self._mutate("experiment", eid, _append)

    def _active_members(self, experiment: dict[str, Any]) -> list[str]:
        """Return joined participants that exist and are not revoked, each once, in join order."""
        members: list[str] = []
        for pid in dict.fromkeys(experiment["participants"]):
            participant = self._load("participant", pid)
            if participant is not None and not participant["revoked"]:
                members.append(pid)
        return members

    # --- Rounds ---

    def start_round(self, eid: str) -> dict[str, Any] | None:
        """Open a round on an experiment; ``None`` when the experiment is unknown.

        The round row is written first, then registered on the experiment
        through the atomic mutation. Experiments have no delete surface, so
        the gate cannot go stale between the two writes.
        """
        experiment = self._load("experiment", eid)
        if experiment is None:
            return None
        active = len(self._active_members(experiment))
        if active < max(1, experiment["min_participants"]):
            raise FederatedRefusal(
                f"experiment has {active} active members; a round needs "
                f"{experiment['min_participants']}"
            )
        rid = uuid.uuid4().hex[:12]
        rnd: dict[str, Any] = {
            "round_id": rid,
            "experiment_id": eid,
            "submissions": [],
            "aggregated": False,
            "global_weights": None,
            "started_at": _now_iso(),
        }
        self._store("round", rid, rnd)

        def _register(data: dict[str, Any]) -> dict[str, Any]:
            """Append the new round to the history in commit order."""
            data["rounds"].append(rid)
            return data

        self._mutate("experiment", eid, _register)
        return rnd

    def get_round(self, rid: str) -> dict[str, Any] | None:
        """Return one round, or ``None``."""
        return self._load("round", rid)

    def submit_update(
        self, rid: str, participant_id: str, weights: list[float], num_samples: int
    ) -> dict[str, Any] | None:
        """Append a weight submission to a round; ``None`` when it is unknown.

        The append runs under the round's stripe lock, so two concurrent
        submissions both land (the former bare ``list.append`` on a shared
        dict entry could lose one under a race).
        """
        current = self._load("round", rid)
        if current is None:
            return None
        experiment = self._load("experiment", current["experiment_id"])
        participant = self._load("participant", participant_id)
        if (
            experiment is None
            or participant_id not in experiment["participants"]
            or participant is None
            or participant["revoked"]
        ):
            raise FederatedRefusal("participant is not an active member of this experiment")
        if type(num_samples) is not int or not 0 <= num_samples < 2**63:
            raise FederatedUpdateShapeError("Invalid sample count")
        if not weights:
            raise FederatedUpdateShapeError("an update needs at least one weight")

        if not all(type(value) in (int, float) and math.isfinite(value) for value in weights):
            raise FederatedUpdateShapeError("Weights must be finite numbers")

        def _append(data: dict[str, Any]) -> dict[str, Any]:
            """Check the current round before consuming the submission slot."""
            if data["aggregated"]:
                raise FederatedRefusal("round is already aggregated")
            submissions = data["submissions"]
            if any(sub["participant_id"] == participant_id for sub in submissions):
                raise FederatedRefusal("participant already submitted to this round")
            if submissions and len(submissions[0]["weights"]) != len(weights):
                raise FederatedUpdateShapeError(
                    f"round updates have {len(submissions[0]['weights'])} weights"
                )
            submissions.append(
                {
                    "participant_id": participant_id,
                    "weights": weights,
                    "num_samples": num_samples,
                }
            )
            return data

        return self._mutate("round", rid, _append)

    def aggregate_round(self, rid: str) -> dict[str, Any] | None:
        """Aggregate a round's submissions with sample-weighted FedAvg.

        Returns the aggregated round, or ``None`` when there is nothing to
        aggregate (the caller distinguishes a missing round by loading it
        first). The mean computes inside the round's own atomic mutation, so
        it covers exactly the submissions that are stored at aggregation
        time.

        FedAvg: global = Σ(n_k · w_k) / Σ(n_k). A zero-sample participant
        must contribute nothing, not weight 1 — otherwise the numerator's
        weights sum to more than the divisor and the weighted mean is
        mis-normalised. When no sample counts are reported at all, fall back
        to an unweighted mean.
        """
        current = self._load("round", rid)
        if current is None:
            return None
        experiment = self._load("experiment", current["experiment_id"])
        if experiment is None:
            raise FederatedRefusal("round has no experiment")
        active = set(self._active_members(experiment))
        quorum = max(1, int(experiment["min_participants"]))

        def _aggregate(data: dict[str, Any]) -> dict[str, Any] | None:
            """Select the first active update per member and close the round once."""
            if data["aggregated"]:
                raise FederatedRefusal("round is already aggregated")
            if not data["submissions"]:
                return None
            subs = _first_active_updates(data["submissions"], active)
            if len(subs) < quorum:
                raise FederatedRefusal(
                    f"round has {len(subs)} updates from active members; aggregation needs {quorum}"
                )
            dim = len(subs[0]["weights"])
            if not dim or any(len(sub["weights"]) != dim for sub in subs):
                raise FederatedRefusal("round contains inconsistent weight dimensions")
            sample_weights, total_samples = _sample_weights(subs)
            columns = zip(*(sub["weights"] for sub in subs), strict=True)
            data["global_weights"] = [
                _weighted_mean(column, sample_weights, total_samples) for column in columns
            ]
            data["aggregated"] = True
            return data

        return self._mutate("round", rid, _aggregate)

    def rounds_by_ids(self, round_ids: list[str]) -> list[dict[str, Any]]:
        """Return the rounds among ``round_ids`` that exist, in the given order."""
        rounds = (self._load("round", rid) for rid in round_ids)
        return [r for r in rounds if r is not None]


def _first_active_updates(
    submissions: list[dict[str, Any]], active: set[str]
) -> list[dict[str, Any]]:
    """Return the first stored update of each active member, in submission order."""
    remaining = active.copy()
    selected = []
    for submission in submissions:
        participant = submission["participant_id"]
        if participant in remaining:
            remaining.remove(participant)
            selected.append(submission)
    return selected


def _sample_weights(submissions: list[dict[str, Any]]) -> tuple[list[int], int]:
    """Sample counts and their total; equal weights when no member reports a sample.

    Parameters
    ----------
    submissions : list[dict[str, Any]]
        Participant contributions used to calculate aggregation weights.

    Returns
    -------
    list[int]
        Sample weights in submission order, equal when no samples were reported.
    int
        Total weight used to normalise the contributions.

    Raises
    ------
    FederatedRefusal
        A count is not an integer in the signed 64-bit non-negative range.
    """
    counts = [submission["num_samples"] for submission in submissions]
    if any(type(count) is not int or not 0 <= count < 2**63 for count in counts):
        raise FederatedRefusal("round contains an invalid sample count")
    total = sum(counts)
    if not total:
        return [1] * len(submissions), len(submissions)
    return counts, total


def _weighted_mean(column: tuple[float, ...], counts: list[int], total: int) -> float:
    """Avoid infinite products and cancellation in sample-weighted sums.

    Binary floats have power-of-two denominators. Aligning them on the largest
    denominator keeps all products and the sum exact until the final division.
    """
    ratios = [value.as_integer_ratio() for value in column]
    denominator = max(d for _, d in ratios)
    numerator = sum(
        n * (denominator // d) * weight for (n, d), weight in zip(ratios, counts, strict=True)
    )
    return numerator / (denominator * total)
