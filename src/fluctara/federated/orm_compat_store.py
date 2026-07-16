# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Federated Compat Store
"""Persistent tenant-scoped store behind the ``/api/v3/federated`` surface.

Participants, experiments and training rounds persist in the ORM
``GenericStore`` (engine ``"federated_compat"``); without a database session
the mixin falls back to an in-memory store.

Tenancy sits on the ``GenericStore.user_id`` COLUMN, replacing the former
module-global ``_participant_owner`` / ``_experiment_owner`` maps: the owner
never lives in the payload and is never serialised, so the wire shape stays
byte-identical to the standalone contract while every read resolves through
:meth:`~fluctara.db.persistent.PersistentEngineMixin._load_owned` — a foreign
resource is indistinguishable from a missing one. A round's owner column is
its parent experiment's owner (experiment owners never change, so the
transitive ownership of the in-memory maps collapses to a direct column).

Budget accounting order: ``aggregate_round`` charges the experiment's epsilon
budget BEFORE completing the round. A failure between the two atomic
mutations therefore leaves the budget conservatively overcharged — never a
released aggregate whose cost went unrecorded (the unsafe direction for a
privacy budget). As before, re-aggregating a round charges again: each
release costs budget.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class ORMFederatedCompatStore(PersistentEngineMixin):
    """Owner-scoped participants, experiments and rounds for the v3 surface."""

    _engine_name = "federated_compat"

    def __init__(self, db: Session | None = None) -> None:
        self._init_persistent(db)

    # --- Participants ---

    def register_participant(self, owner: str, record: dict[str, Any]) -> None:
        """Persist a participant record owned by ``owner``."""
        self._store("participant", record["id"], record, user_id=owner)

    def get_participant(self, owner: str, pid: str) -> dict[str, Any] | None:
        """Owner-scoped read; a foreign participant is ``None`` like a missing one."""
        return self._load_owned("participant", pid, owner)

    def list_participants(self, owner: str, status: str | None = None) -> list[dict[str, Any]]:
        """The caller's own participants in registration order."""
        rows = self._list_entities("participant", user_id=owner, limit=None)
        if status is not None:
            rows = [p for p in rows if p["status"] == status]
        return sorted(rows, key=lambda p: (p["registered_at"], p["id"]))

    def drop_participant(self, owner: str, pid: str) -> bool:
        """Mark the caller's participant dropped.

        ``False`` for a missing participant, a foreign one, or one already
        dropped — the route conflates all three into the same 400, so
        ownership is not disclosed. Gate-then-mutate is sound because owners
        never change in this engine.
        """
        if self._load_owned("participant", pid, owner) is None:
            return False

        def _drop(data: dict[str, Any]) -> dict[str, Any] | None:
            if data["status"] == "dropped":
                return None
            data["status"] = "dropped"
            return data

        return self._mutate("participant", pid, _drop) is not None

    def participant_count(self, owner: str) -> int:
        """Number of participants the caller registered."""
        return self._count_entities("participant", user_id=owner)

    # --- Experiments ---

    def create_experiment(self, owner: str, record: dict[str, Any]) -> None:
        """Persist an experiment record owned by ``owner``."""
        self._store("experiment", record["id"], record, user_id=owner)

    def get_experiment(self, owner: str, eid: str) -> dict[str, Any] | None:
        """Owner-scoped read; a foreign experiment is ``None`` like a missing one."""
        return self._load_owned("experiment", eid, owner)

    def list_experiments(self, owner: str) -> list[dict[str, Any]]:
        """The caller's own experiments in creation order."""
        rows = self._list_entities("experiment", user_id=owner, limit=None)
        return sorted(rows, key=lambda e: (e["created_at"], e["id"]))

    def experiment_count(self, owner: str) -> int:
        """Number of experiments the caller created."""
        return self._count_entities("experiment", user_id=owner)

    def add_participant_to_experiment(self, owner: str, eid: str, pid: str) -> bool:
        """Enrol the caller's participant into the caller's experiment.

        Both resources must be the caller's own; any miss returns ``False``
        (the route's conflated 400), so neither a foreign experiment nor a
        foreign participant can be probed.
        """
        if self._load_owned("participant", pid, owner) is None:
            return False
        if self._load_owned("experiment", eid, owner) is None:
            return False

        def _enrol(data: dict[str, Any]) -> dict[str, Any]:
            if pid not in data["participant_ids"]:
                data["participant_ids"].append(pid)
            return data

        return self._mutate("experiment", eid, _enrol) is not None

    # --- Rounds ---

    def start_round(self, owner: str, eid: str) -> dict[str, Any] | None:
        """Open a training round on the caller's experiment.

        ``None`` for a missing/foreign experiment or an exhausted budget (the
        route conflates both). The round-number increment runs under the
        experiment's atomic mutation, so two concurrent starts get distinct
        numbers; the round row carries the experiment owner on its own
        owner column.
        """
        if self._load_owned("experiment", eid, owner) is None:
            return None

        def _advance(data: dict[str, Any]) -> dict[str, Any] | None:
            if data["dp_budget"]["exhausted"]:
                return None
            data["current_round"] += 1
            return data

        exp = self._mutate("experiment", eid, _advance)
        if exp is None:
            return None
        round_id = f"rnd_{uuid.uuid4().hex[:12]}"
        record = {
            "id": round_id,
            "experiment_id": eid,
            "round_number": exp["current_round"],
            "status": "training",
            "participant_ids": list(exp["participant_ids"]),
            "updates": [],
            "epsilon_cost": 0.0,
            "global_metrics": {},
            "aggregated_weights": {},
            "started_at": _now_iso(),
        }
        self._store("round", round_id, record, user_id=owner)
        return record

    def get_round(self, owner: str, round_id: str) -> dict[str, Any] | None:
        """Owner-scoped read; a foreign round is ``None`` like a missing one."""
        return self._load_owned("round", round_id, owner)

    def submit_update(self, owner: str, round_id: str, update: dict[str, Any]) -> bool:
        """Append a weight update to the caller's training round.

        ``False`` when the round is missing/foreign, not in the training
        state, or the participant is not enrolled in it — the route conflates
        all of them into the same 400. The append runs under the round's
        stripe lock, so concurrent submissions all land.
        """
        if self._load_owned("round", round_id, owner) is None:
            return False

        def _append(data: dict[str, Any]) -> dict[str, Any] | None:
            if data["status"] != "training":
                return None
            if update["participant_id"] not in data["participant_ids"]:
                return None
            data["updates"].append(update)
            return data

        return self._mutate("round", round_id, _append) is not None

    def rounds_for_experiment(self, owner: str, eid: str) -> list[dict[str, Any]]:
        """The caller's rounds belonging to one experiment, by round number."""
        rows = self._list_entities("round", user_id=owner, limit=None)
        mine = [r for r in rows if r["experiment_id"] == eid]
        return sorted(mine, key=lambda r: r["round_number"])

    def round_count(self, owner: str) -> int:
        """Number of rounds across the caller's experiments."""
        return self._count_entities("round", user_id=owner)

    def charge_and_complete_round(
        self, owner: str, eid: str, round_id: str
    ) -> dict[str, Any] | None:
        """Charge the experiment's epsilon budget, then complete the round.

        Gates: the experiment must be the caller's own, the round must belong
        to it, and the round must hold at least one update; any miss returns
        ``None`` (the route's conflated 400), so nothing is disclosed and a
        foreign tenant's budget cannot be charged.

        The budget charge lands BEFORE the round completes (see the module
        docstring for why overcharging is the fail-safe direction). The
        per-key weight mean and metric averages compute inside the round's
        own atomic mutation, so they cover exactly the updates stored at
        completion time.
        """
        exp = self._load_owned("experiment", eid, owner)
        if exp is None:
            return None
        rnd = self._load_owned("round", round_id, owner)
        if rnd is None or rnd["experiment_id"] != eid or not rnd["updates"]:
            return None

        epsilon_cost = round(exp["dp_budget"]["epsilon"] / 10.0, 4)

        def _charge(data: dict[str, Any]) -> dict[str, Any]:
            budget = data["dp_budget"]
            budget["epsilon_spent"] = round(budget["epsilon_spent"] + epsilon_cost, 4)
            budget["remaining"] = round(budget["epsilon"] - budget["epsilon_spent"], 4)
            budget["exhausted"] = budget["remaining"] <= 0.0
            return data

        self._mutate("experiment", eid, _charge)

        def _complete(data: dict[str, Any]) -> dict[str, Any]:
            # The gate saw a non-empty update list and updates only ever
            # grow (nothing removes them), so no emptiness re-check here.
            data["aggregated_weights"] = _aggregate_weights(data["updates"])
            data["global_metrics"] = _average_metrics(data["updates"])
            data["epsilon_cost"] = epsilon_cost
            data["status"] = "completed"
            data["completed_at"] = _now_iso()
            return data

        return self._mutate("round", round_id, _complete)


def _aggregate_weights(updates: list[dict[str, Any]]) -> dict[str, float]:
    """Per-key arithmetic mean across submitted updates (non-empty by gate)."""
    accum: dict[str, float] = {}
    for upd in updates:
        for k, v in upd["weights"].items():
            accum[k] = accum.get(k, 0.0) + float(v)
    n = len(updates)
    return {k: round(v / n, 6) for k, v in accum.items()}


def _average_metrics(updates: list[dict[str, Any]]) -> dict[str, float]:
    """Per-key mean over whichever updates reported each metric."""
    metric_sums: dict[str, float] = {}
    metric_counts: dict[str, int] = {}
    for upd in updates:
        for k, v in upd["metrics"].items():
            metric_sums[k] = metric_sums.get(k, 0.0) + float(v)
            metric_counts[k] = metric_counts.get(k, 0) + 1
    return {k: round(metric_sums[k] / metric_counts[k], 6) for k in metric_sums}
