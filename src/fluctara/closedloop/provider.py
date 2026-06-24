# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-loop coordinator provider
"""Process-wide ClosedLoopCoordinator shared by every surface.

The REST routes, the WebSocket handler and the session orchestrator each used to
hold their own ClosedLoopCoordinator, so GET /closedloop/status (the REST one)
never reflected adaptations made over the WebSocket or inside an orchestrated
session. They now resolve the coordinator through this single provider — the same
pattern as platform.user_store_provider — so the adaptation state is one source of
truth across all three.
"""

from __future__ import annotations

from fluctara.closedloop.coordinator import ClosedLoopCoordinator

_coordinator: ClosedLoopCoordinator | None = None


def get_coordinator() -> ClosedLoopCoordinator:
    """Return the process-wide coordinator, creating it on first use."""
    global _coordinator
    if _coordinator is None:
        _coordinator = ClosedLoopCoordinator()
    return _coordinator


def set_coordinator(coordinator: ClosedLoopCoordinator | None) -> None:
    """Install (or clear) the shared coordinator — used by tests for isolation."""
    global _coordinator
    _coordinator = coordinator
