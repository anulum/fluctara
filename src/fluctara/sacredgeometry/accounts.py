# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — VIBRANA state per account
"""One sacred-geometry visualizer per authenticated account.

The VIBRANA REST routes, the ``/ws/vibrana`` socket and the VIBRANA-entrainment status
read and change a :class:`SacredGeometryVisualizer`'s mode, pattern, session, coherence and
petals. A single process-wide visualizer let one account's ``/configure`` or session change
what every other account saw and synchronised with. Each account now owns its visualizer,
created on first use and shared by that account's REST calls and sockets, so an account's
configuration follows it across the three surfaces and never reaches another account.
State lives in this process and resets when it restarts, as it did before.
"""

from __future__ import annotations

from threading import Lock

from fluctara.sacredgeometry.visualizer import SacredGeometryVisualizer

_lock = Lock()
_visualizers: dict[str, SacredGeometryVisualizer] = {}


def visualizer_for(owner: str) -> SacredGeometryVisualizer:
    """Return ``owner``'s visualizer, creating it on first use."""
    if not owner:
        raise ValueError("owner must name an authenticated account")
    with _lock:
        visualizer = _visualizers.get(owner)
        if visualizer is None:
            visualizer = _visualizers[owner] = SacredGeometryVisualizer()
        return visualizer


def erase_user_data(user_id: str) -> int:
    """Remove an account's visualizer and clear state still referenced by an open socket."""
    with _lock:
        visualizer = _visualizers.pop(user_id, None)
        if visualizer is None:
            return 0
        visualizer.reset()
        return 1


def reset_visualizers() -> None:
    """Forget every account's visualizer (used by tests and process shutdown)."""
    with _lock:
        _visualizers.clear()


__all__ = ["erase_user_data", "reset_visualizers", "visualizer_for"]
