# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Lazarus WebSocket
"""Lazarus protocol WebSocket — real-time phase evolution and healing state.

The `/ws/lazarus` path is a frozen external contract (Lazarus Protocol =
public brand); the implementation is the content-named
`fluctara.coherencehealing.CoherenceHealingSimulator` (P2 rename 2026-07-13).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import TYPE_CHECKING, Any
from weakref import WeakValueDictionary

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from fluctara.api.v1.privacy import biometric_choice_refusal_reason
from fluctara.coherencehealing.simulator import (
    CoherenceHealingSimulator,
    UnknownHealingTargetError,
    shared_engine,
    with_provenance,
)
from fluctara.ws.auth import authenticate_ws, biometric_choice_required_frame
from fluctara.ws.command_frames import receive_command

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from fluctara.coherencehealing.persistence import PersistedHealingSessions

router = APIRouter()

# An entry lasts while a tab of the account holds or awaits it. A lock belongs to one loop.
_turns: WeakValueDictionary[tuple[asyncio.AbstractEventLoop, str], asyncio.Lock] = (
    WeakValueDictionary()
)


def _get_engine() -> CoherenceHealingSimulator:
    """Return the healing engine shared with the other transport (see ``shared_engine``)."""
    return shared_engine()


def _default_session_factory() -> Session:
    """Open a database session on the process-wide engine.

    Import the engine lazily so only a call to ``get_session`` initialises the
    database.
    """
    from fluctara.db.engine import get_session

    return get_session()


# Swappable seam for tests: each handled message opens one session from here,
# does its work, and closes it — the same durable ``coherencehealing`` row the
# REST route writes, so socket and POST share state and survive a restart.
_session_factory: Callable[[], Session] = _default_session_factory


def _persisted(db: Session) -> PersistedHealingSessions:
    """Bind the shared Lazarus engine to the database session for this message."""
    from fluctara.coherencehealing.persistence import PersistedHealingSessions

    return PersistedHealingSessions(_get_engine(), db)


def _turn(user_id: str) -> asyncio.Lock:
    """Return the lock that keeps the steps of one account's tabs one after the other."""
    key = (asyncio.get_running_loop(), user_id)
    lock = _turns.get(key)
    if lock is None:
        lock = _turns[key] = asyncio.Lock()
    return lock


def _refused(message: str) -> dict[str, Any]:
    """Return the error frame with an authored message."""
    return {"type": "error", "msg": message}


def _start(svc: PersistedHealingSessions, user_id: str, msg: dict[str, Any]) -> dict[str, Any]:
    """Replace the caller's session with a new one for the named target."""
    try:
        session = svc.start(msg.get("target", "stress_reduction"), user_id)
    except UnknownHealingTargetError as exc:
        return _refused(str(exc))
    return {"type": "started", "session_id": session.session_id, "target": session.target.value}


def _update(svc: PersistedHealingSessions, user_id: str, msg: dict[str, Any]) -> dict[str, Any]:
    """Advance the caller's session; a coherence that they name needs their biometric choice."""
    dt = msg.get("dt", 0.01)
    bio = msg.get("biometric_coherence", 0.0)
    # The comparisons refuse NaN too, and a whole number that no float can hold.
    if isinstance(dt, bool) or not isinstance(dt, int | float) or not 0.0 < dt <= 60.0:
        return _refused("dt must be finite and in (0, 60]")
    if isinstance(bio, bool) or not isinstance(bio, int | float) or not 0.0 <= bio <= 1.0:
        return _refused("biometric_coherence must be finite and in [0, 1]")
    manual = "biometric_coherence" in msg
    refusal = biometric_choice_refusal_reason(user_id) if manual else None
    if refusal is not None:
        return biometric_choice_required_frame(refusal)
    step = svc.update(float(dt), float(bio), user_id)
    return {"type": "state", **with_provenance(step, manual=manual)}


def _stop(svc: PersistedHealingSessions, user_id: str, _msg: dict[str, Any]) -> dict[str, Any]:
    """End the caller's session and return its summary."""
    return {"type": "stopped", **svc.stop(user_id)}


def _status(svc: PersistedHealingSessions, user_id: str, _msg: dict[str, Any]) -> dict[str, Any]:
    """Return whether the caller has a session, and its state."""
    session = svc.get(user_id)
    if session is None:
        return {"type": "status", "active": False}
    return {
        "type": "status",
        "active": True,
        "phi": round(session.phi, 4),
        "theurgic_mode": session.theurgic_mode,
    }


_ACTIONS: dict[str, Callable[[PersistedHealingSessions, str, dict[str, Any]], dict[str, Any]]] = {
    "start": _start,
    "update": _update,
    "stop": _stop,
    "status": _status,
}


def _reply(user_id: str, msg: dict[str, Any]) -> dict[str, Any]:
    """Answer one command with a database session of its own; runs outside the event loop."""
    action = msg.get("action")
    answer = _ACTIONS.get(action) if isinstance(action, str) else None
    if answer is None:
        return _refused(f"unknown action: {action}")
    db = _session_factory()
    try:
        return answer(_persisted(db), user_id, msg)
    finally:
        db.close()


@router.websocket("/ws/lazarus/{session_id}")
async def lazarus_stream(ws: WebSocket, session_id: str) -> None:
    """Stream Lazarus phase evolution and session state over the authenticated socket.

    One process-global engine backs every socket and, through the store of each message, the
    same durable session row that the REST route writes, so each action is scoped to the
    authenticated user: the engine keys the healing session (live Phi, per-layer activation
    and epigenetic markers, all biometric-driven) by owner, and a foreign or absent id folds
    into an inactive / no-session result. The path ``session_id`` is not an ownership token
    and is not consulted.
    """
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return
    try:
        while True:
            msg = await receive_command(ws)
            if msg is None:
                continue
            async with _turn(user_id):
                reply = await run_in_threadpool(_reply, user_id, msg)
            await ws.send_json(reply)
    except WebSocketDisconnect:
        pass
