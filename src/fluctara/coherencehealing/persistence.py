# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Lazarus session persistence
"""Durable per-user persistence for Lazarus (coherence-healing) sessions.

The REST routes and WebSocket share one simulator in each process.
The simulator keeps a session, a phase vector and an optional native handle
for each owner. A process restart discards this working state.

With a database session, :class:`PersistedHealingSessions` records the
session and its phases in ``GenericStore`` under engine ``coherencehealing``.
The first access for an owner with no live session restores the stored
state. A live session takes precedence over a stored copy. Without a
database, each wrapper keeps its own in-memory store.

Fidelity boundary
-----------------
The persisted phase vector *is* the complete integrator state of the 16-layer
healing-Kuramoto model. When ``fluctara_engine.RustHealingKuramoto`` is present,
:meth:`~fluctara.coherencehealing.simulator.CoherenceHealingSimulator.restore_session`
hydrates a fresh per-owner native engine via ``set_phases`` and
``set_target_weights``; when the compiled extension is absent, the pure-Python
twin continues under the identical canonical coupling matrix and narrow-band
angular rates. ``started_at`` is a process-relative monotonic clock; only its
wall-clock twin is stored, and ``started_at`` is reconstructed from it on load
so the end-of-session duration stays correct across a process boundary.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

import numpy as np
import numpy.typing as npt

from fluctara.coherencehealing.simulator import (
    CoherenceHealingSimulator,
    HealingSession,
    HealingTarget,
    LayerState,
)
from fluctara.db.persistent import PersistentEngineMixin

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


class LazarusSessionStore(PersistentEngineMixin):
    """ORM persistence of one live healing session per owner (engine ``"coherencehealing"``).

    A single owner-scoped ``session`` entity holds the serialised
    :class:`~fluctara.coherencehealing.simulator.HealingSession` plus its phase
    vector; the owner is the authenticated ``user_id`` on the store's ``user_id``
    column, so one account can never load or clear another's session.
    """

    _engine_name = "coherencehealing"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Use the supplied database session or keep records in this store instance."""
        self._init_persistent(db)

    @staticmethod
    def _encode(session: HealingSession, phases: npt.NDArray[np.float64]) -> dict[str, Any]:
        """Serialise a live session and its phase vector to a JSON-safe payload."""
        return {
            "session_id": session.session_id,
            "target": session.target.value,
            "phi": float(session.phi),
            "alpha_heal": float(session.alpha_heal),
            "theurgic_mode": bool(session.theurgic_mode),
            "vibrana_strength": float(session.vibrana_strength),
            "adaptation_count": int(session.adaptation_count),
            "layers": [
                [float(ls.coherence), float(ls.phase), float(ls.activation)]
                for ls in session.layers
            ],
            "epigenetic_markers": {k: float(v) for k, v in session.epigenetic_markers.items()},
            "phases": [float(x) for x in phases],
            "started_at_wall": float(session.started_at_wall),
        }

    @staticmethod
    def _decode(data: dict[str, Any]) -> tuple[HealingSession, list[float]]:
        """Rebuild a session (and its phase vector) from a stored payload.

        ``started_at`` is reconstructed as ``monotonic_now - real_elapsed`` from
        the stored wall-clock start, so the monotonic duration read at
        ``end_session`` reflects the true elapsed time even across a restart.
        """
        wall_start = float(data.get("started_at_wall", 0.0))
        elapsed = max(0.0, time.time() - wall_start) if wall_start > 0.0 else 0.0
        session = HealingSession(
            session_id=str(data["session_id"]),
            target=HealingTarget(data["target"]),
            phi=float(data["phi"]),
            alpha_heal=float(data["alpha_heal"]),
            theurgic_mode=bool(data["theurgic_mode"]),
            vibrana_strength=float(data["vibrana_strength"]),
            adaptation_count=int(data["adaptation_count"]),
            layers=[LayerState(coherence=c, phase=p, activation=a) for c, p, a in data["layers"]],
            started_at=time.monotonic() - elapsed,
            started_at_wall=wall_start,
            epigenetic_markers={k: float(v) for k, v in data["epigenetic_markers"].items()},
        )
        phases = [float(x) for x in data["phases"]]
        return session, phases

    def save(self, owner: str, session: HealingSession, phases: npt.NDArray[np.float64]) -> None:
        """Upsert the owner's live session and phase vector."""
        self._store("session", owner, self._encode(session, phases), user_id=owner)

    def load(self, owner: str) -> tuple[HealingSession, list[float]] | None:
        """Return the owner's persisted session and phase vector, or ``None`` if none."""
        data = self._load_owned("session", owner, owner)
        if data is None:
            return None
        return self._decode(data)

    def delete(self, owner: str) -> bool:
        """Remove the owner's persisted session; ``True`` if a row was deleted."""
        return self._delete("session", owner)


class PersistedHealingSessions:
    """A healing engine backed by :class:`LazarusSessionStore`.

    Wraps a process-global :class:`CoherenceHealingSimulator` with a per-request
    store so each transport (REST, WebSocket) hydrates an owner's session on first
    touch and writes it back after every mutation — the same durable row for both,
    surviving a restart.
    """

    def __init__(self, engine: CoherenceHealingSimulator, db: Session | None) -> None:
        """Pair the simulator with a database session or an instance-local store."""
        self._engine = engine
        self._store = LazarusSessionStore(db)

    def _hydrate(self, owner: str) -> None:
        """Load the owner's session from the store into the engine if not live."""
        if self._engine.session_of(owner) is not None:
            return
        restored = self._store.load(owner)
        if restored is None:
            return
        session, phases = restored
        self._engine.restore_session(owner, session, np.asarray(phases, dtype=np.float64))

    def _persist(self, owner: str) -> None:
        """Save the live session and its phase vector together when both exist."""
        session = self._engine.session_of(owner)
        phases = self._engine.phases_of(owner)
        if session is not None and phases is not None:
            self._store.save(owner, session, phases)

    def start(self, target: str, owner: str) -> HealingSession:
        """Replace this owner's simulation and save its initial phases."""
        session = self._engine.create_session(target, owner=owner)
        self._persist(owner)
        return session

    def update(self, dt: float, biometric_coherence: float, owner: str) -> dict[str, Any]:
        """Restore the session if needed, advance it and save the resulting phases.

        An owner without a session receives the simulator error and no new row.
        """
        self._hydrate(owner)
        result = self._engine.update(dt, biometric_coherence, owner=owner)
        self._persist(owner)
        return result

    def get(self, owner: str) -> HealingSession | None:
        """Return the live session, loading the stored state on first access if present."""
        self._hydrate(owner)
        return self._engine.session_of(owner)

    def stop(self, owner: str) -> dict[str, Any]:
        """Summarise the session if present and remove the stored copy for this owner."""
        self._hydrate(owner)
        summary = self._engine.end_session(owner=owner)
        self._store.delete(owner)
        return summary


def forget_coherence_healing_biometrics(user_id: str, db: Session) -> int:
    """Delete persisted and live in-memory coherence-healing state for ``user_id``."""
    from fluctara.coherencehealing.simulator import shared_engine

    db_removed = int(LazarusSessionStore(db).delete(user_id))
    mem_removed = shared_engine().forget_owner(user_id)
    return db_removed + mem_removed
