# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Optimiser outcome persistence
"""Durable per-user outcome log for the protocol-optimisation bandit.

The :class:`~fluctara.intelligence.optimizer.ProtocolOptimizer` is an in-memory
UCB1 + Q-learning bandit: its learned arm statistics live in process memory and
reset on every restart, so without persistence the optimiser cold-starts after
each deploy and never accumulates a user's real outcome history.

This module records every reported outcome to the shared ``GenericStore`` and
replays a user's history back into the optimiser on first access in a process
(see ``hydrate_optimizer``). Together they turn the optimiser from
cold-start-every-restart into a durable learner — the data-capture half of the
"already-real maths, just needs data flow" gap, with no new table or migration.
"""

from __future__ import annotations

import math
import uuid
from typing import Any, Literal

from fluctara.db.deps import Session
from fluctara.db.models import GenericStore
from fluctara.db.persistent import PersistentEngineMixin


def is_session_reward(outcome: dict[str, Any], user_id: str) -> bool:
    """Recognise attributed EVS rewards and the exact pre-attribution wire format.

    Old session and direct rewards could be identical. Only the historical
    four fields, two floating-point parameters and bounded EVS reward qualify.
    Explicit provenance takes precedence over any matching parameters.
    """
    if outcome.get("user_id") != user_id:
        return False
    if "source" in outcome:
        return bool(outcome["source"] == "session_evs")
    if outcome.keys() != {"user_id", "goal", "params", "reward"}:
        return False
    params, reward = outcome["params"], outcome["reward"]
    return (
        outcome["goal"] == "maximize_entrainment"
        and isinstance(params, dict)
        and params.keys() == {"beat_frequency", "modulation_depth"}
        and all(isinstance(v, float) and math.isfinite(v) for v in params.values())
        and isinstance(reward, float)
        and 0.0 <= reward <= 1.0
    )


def replay_rewards(db: Session, user_id: str, goal: str) -> list[tuple[str, dict[str, Any]]]:
    """Load the same replay window as history, with original row IDs for revocation."""
    store = OptimizerOutcomeStore(db)
    rows = (
        db.query(GenericStore.entity_id, GenericStore.data_json)
        .filter_by(engine=store._engine_name, entity_type="outcome", user_id=user_id)
        .order_by(GenericStore.created_at.desc(), GenericStore.id.desc())
        .limit(10_000)
        .all()
    )
    return [
        (key, item)
        for key, payload in reversed(rows)
        if (item := store._decode_payload(payload)).get("goal") == goal
    ]


class OptimizerOutcomeStore(PersistentEngineMixin):
    """Append-only persistence for protocol-optimiser outcomes, keyed by user."""

    _engine_name = "intelligence_optimizer"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Bind the store to ``db``, or keep observations in memory without one."""
        self._init_persistent(db)

    def append(
        self,
        user_id: str,
        goal: str,
        params: dict[str, float],
        reward: float,
        *,
        source: Literal["direct", "session_evs"] = "direct",
    ) -> str:
        """Persist the server-assigned origin separately from caller-controlled parameters."""
        outcome_id = f"out_{uuid.uuid4().hex[:16]}"
        self._store(
            "outcome",
            outcome_id,
            {
                "user_id": user_id,
                "goal": goal,
                "params": dict(params),
                "reward": float(reward),
                "source": source,
            },
            user_id=user_id,
        )
        return outcome_id

    def still_present(self, user_id: str, outcome_id: str) -> bool:
        """Check the durable row behind a cached session reward in another worker."""
        return self._load_owned("outcome", outcome_id, user_id) is not None

    def history(self, user_id: str, goal: str, limit: int = 10_000) -> list[dict[str, Any]]:
        """Every persisted outcome for (user, goal), oldest-first for replay."""
        rows = self._list_entities("outcome", user_id=user_id, limit=limit)
        matching = [r for r in rows if r.get("goal") == goal]
        # _list_entities returns newest-first; replay chronologically.
        matching.reverse()
        return matching
