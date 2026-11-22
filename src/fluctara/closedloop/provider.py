# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-loop coordinator provider
"""One closed-loop coordinator per account, shared by every surface that account uses.

The coordinator holds live adaptation state: what the loop is doing now, and the events it
produced. It used to be a single process-wide instance, so every signed-in account drove the
same loop — one person's ingested heart-rate and EEG changed another person's adaptation, and
``GET /api/v1/closedloop/status`` answered with whatever the last caller had started.

Each account now has its own coordinator, created on first use and bounded the same way the
other live signal state is: the least recently used account is evicted beyond the cap, and an
account idle past the limit is dropped. The REST routes, the WebSocket handler and the session
orchestrator resolve the same instance for one account, so a session started over the socket is
the session the REST status describes.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.platform.account_state import AccountState

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

_coordinators: AccountState[ClosedLoopCoordinator] = AccountState(ClosedLoopCoordinator)
_demo_coordinators: AccountState[ClosedLoopCoordinator] = AccountState(ClosedLoopCoordinator)


def get_coordinator(account_id: str) -> ClosedLoopCoordinator:
    """Return the account's coordinator, creating it on first use."""
    return _coordinators.get(account_id)


def get_demo_coordinator(account_id: str) -> ClosedLoopCoordinator:
    """Return the account's demonstration coordinator, creating it on first use.

    A demonstration loop runs on synthetic signals the server makes; it is a separate instance,
    so it never shares state, history or sensors with the account's own loop and holds no
    reading for a withdrawal to forget.
    """
    return _demo_coordinators.get(account_id)


def discard_coordinator(account_id: str) -> None:
    """Forget the account's coordinator, if it holds one."""
    _coordinators.discard(account_id)


def forget_coordinator(user_id: str, db: Session) -> int:
    """Stop and drop ``user_id``'s coordinator with its ingested frames and adaptation history.

    The ``PUR-BIOMETRIC`` withdrawal calls this through
    :data:`fluctara.privacy.biometric_retention.BIOMETRIC_FORGETTERS`. The coordinator lives
    in process memory, so ``db`` is not needed, and none is created just to forget it. The
    REST routes and the socket resolve the coordinator for every request and message, so the
    next one starts from a new, stopped coordinator. Returns 1 when the account held one and
    0 otherwise.
    """
    del db
    coordinator = _coordinators.pop(user_id)
    if coordinator is None:
        return 0
    coordinator.stop()
    return 1


def set_coordinator(account_id: str, coordinator: ClosedLoopCoordinator | None) -> None:
    """Install a coordinator for one account, or drop it when ``coordinator`` is ``None``.

    Tests use this to hold a coordinator they can inspect; nothing in the application calls it.
    """
    if coordinator is None:
        _coordinators.discard(account_id)
        return
    _coordinators.set(account_id, coordinator)


def reset_coordinators() -> None:
    """Drop every account's coordinator and demonstration coordinator; used by tests."""
    _coordinators.clear()
    _demo_coordinators.clear()
