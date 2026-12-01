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

import uuid
from typing import Any

from fluctara.db.deps import Session
from fluctara.db.persistent import PersistentEngineMixin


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
    ) -> None:
        """Persist a single reported outcome for (user, goal)."""
        outcome_id = f"out_{uuid.uuid4().hex[:16]}"
        self._store(
            "outcome",
            outcome_id,
            {"user_id": user_id, "goal": goal, "params": dict(params), "reward": float(reward)},
            user_id=user_id,
        )

    def history(self, user_id: str, goal: str, limit: int = 10_000) -> list[dict[str, Any]]:
        """Every persisted outcome for (user, goal), oldest-first for replay."""
        rows = self._list_entities("outcome", user_id=user_id, limit=limit)
        matching = [r for r in rows if r.get("goal") == goal]
        # _list_entities returns newest-first; replay chronologically.
        matching.reverse()
        return matching
