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
the session the REST status describes. When ``FLUCTARA_CLOSEDLOOP_STATE_DB_PATH`` is set,
real account coordinators additionally mirror status, history, stop signals, and biometric
erasures across worker processes via
:class:`~fluctara.closedloop.state_mirror.ClosedLoopStateMirror`.
"""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.closedloop.state_mirror import ClosedLoopStateMirror
from fluctara.config import closedloop_state_db_path
from fluctara.platform.account_state import AccountState

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

_coordinators: AccountState[ClosedLoopCoordinator] = AccountState(ClosedLoopCoordinator)
_demo_coordinators: AccountState[ClosedLoopCoordinator] = AccountState(ClosedLoopCoordinator)
_mirror_lock = threading.Lock()
_explicit_mirror: ClosedLoopStateMirror | None = None
_env_mirror: ClosedLoopStateMirror | None = None
_env_mirror_path: str | None = None


def get_state_mirror() -> ClosedLoopStateMirror | None:
    """Return the configured cross-worker state mirror, or ``None`` when single-process."""
    global _env_mirror, _env_mirror_path
    with _mirror_lock:
        if _explicit_mirror is not None:
            return _explicit_mirror
        configured_path = closedloop_state_db_path()
        if not configured_path:
            if _env_mirror is not None:
                _env_mirror.close()
                _env_mirror = None
                _env_mirror_path = None
            return None
        if _env_mirror is not None and _env_mirror_path == configured_path:
            return _env_mirror
        if _env_mirror is not None:
            _env_mirror.close()
        _env_mirror = ClosedLoopStateMirror(configured_path)
        _env_mirror_path = configured_path
        return _env_mirror


def set_state_mirror(mirror: ClosedLoopStateMirror | None) -> None:
    """Install or clear an explicit cross-worker state mirror (used by tests and callers)."""
    global _explicit_mirror
    with _mirror_lock:
        _explicit_mirror = mirror


def get_coordinator(account_id: str) -> ClosedLoopCoordinator:
    """Return the account's coordinator, creating it on first use."""
    coordinator = _coordinators.get(account_id)
    mirror = get_state_mirror()
    coordinator.attach_state_mirror(mirror, account_id if mirror is not None else None)
    return coordinator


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
    :data:`fluctara.privacy.biometric_retention.BIOMETRIC_FORGETTERS`. Both the
    process-local coordinator and any cross-worker mirrored snapshot for
    ``user_id`` are removed so no other worker continues serving or driving the
    withdrawn loop. Returns 1 when local or mirrored state existed and 0
    otherwise.
    """
    del db
    coordinator = _coordinators.pop(user_id)
    try:
        mirror = get_state_mirror()
        mirrored = mirror.delete(user_id) if mirror is not None else False
    finally:
        if coordinator is not None:
            coordinator.erase_local_state()
    return 1 if (coordinator is not None or mirrored) else 0


def set_coordinator(account_id: str, coordinator: ClosedLoopCoordinator | None) -> None:
    """Install a coordinator for one account, or drop it when ``coordinator`` is ``None``.

    Tests use this to hold a coordinator they can inspect; nothing in the application calls it.
    """
    if coordinator is None:
        _coordinators.discard(account_id)
        return
    _coordinators.set(account_id, coordinator)


def reset_coordinators() -> None:
    """Drop every account's coordinator, demo coordinator, and cached state mirror."""
    global _explicit_mirror, _env_mirror, _env_mirror_path
    _coordinators.clear()
    _demo_coordinators.clear()
    with _mirror_lock:
        if _env_mirror is not None:
            _env_mirror.close()
        _env_mirror = None
        _env_mirror_path = None
        _explicit_mirror = None
