# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Washout tracker persistence
"""Durable per-user persistence for the post-session washout tracker.

The washout routes accumulated each user's :class:`~fluctara.intelligence.washout.WashoutTracker`
(peak effect + decay observations, from which a personal half-life is estimated)
in a process-global ``_washout_trackers`` dict — a user's decay curve, and the
half-life learned from it, reset on every restart.

The washout endpoints are low-frequency (a handful of calls per session, not a
per-sample hot path), so this store is the **authority**: each mutation is an
atomic read-modify-write of one owner-keyed ``tracker`` row (via ``_mutate``, so
two concurrent baselines for one user cannot lose an observation), and each read
rebuilds the tracker from the row. There is no in-memory cache to drift, and the
owner is the authenticated token subject on the ``user_id`` column, so a caller
only ever touches their own tracker regardless of any id in the request path.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from fluctara.db.persistent import PersistentEngineMixin
from fluctara.intelligence.washout import WashoutTracker

if TYPE_CHECKING:
    from sqlalchemy.orm import Session


class WashoutStore(PersistentEngineMixin):
    """ORM persistence of per-user washout trackers (engine ``"intelligence_washout"``)."""

    _engine_name = "intelligence_washout"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Bind the store to ``db``, or keep trackers in memory without one."""
        self._init_persistent(db)

    def _apply(self, user_id: str, change: Callable[[WashoutTracker], None]) -> None:
        """Atomically load the owner's tracker, apply ``change``, and persist it."""

        def mutate(current: dict[str, Any]) -> dict[str, Any]:
            tracker = WashoutTracker.from_dict(current)
            change(tracker)
            return tracker.to_dict()

        self._mutate(
            "tracker",
            user_id,
            mutate,
            user_id=user_id,
            create_default=lambda: WashoutTracker().to_dict(),
        )

    def set_peak(self, user_id: str, peak_evs: float) -> None:
        """Set the owner's peak effect and persist the tracker."""
        self._apply(user_id, lambda tracker: tracker.set_peak(peak_evs))

    def record_baseline(
        self, user_id: str, measured_effect: float, hours_since_session: float
    ) -> None:
        """Record an effect measurement for the owner and persist the tracker."""
        self._apply(
            user_id, lambda tracker: tracker.record_baseline(measured_effect, hours_since_session)
        )

    def load(self, user_id: str) -> WashoutTracker:
        """Return the owner's tracker, or an empty one if they have none stored."""
        data = self._load_owned("tracker", user_id, user_id)
        return WashoutTracker.from_dict(data or {})

    def half_life(self, user_id: str) -> float | None:
        """Return the owner's estimated half-life in hours, or ``None`` without enough data."""
        return self.load(user_id).estimate_half_life()

    def effect_remaining(self, user_id: str, hours_since: float) -> float:
        """Return the owner's predicted effect ``hours_since`` after a session (0 if unknown)."""
        return self.load(user_id).effect_remaining(hours_since)
