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

from collections.abc import Callable
from typing import TYPE_CHECKING

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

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


@router.websocket("/ws/lazarus/{session_id}")
async def lazarus_stream(ws: WebSocket, session_id: str) -> None:
    """Stream Lazarus phase evolution and session state over the authenticated socket."""
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return

    # One process-global engine backs every socket and — via the per-message
    # store — the same durable session row the REST route writes, so each action
    # is scoped to the authenticated user: the engine keys the healing session
    # (live Phi, per-layer activation and epigenetic markers, all biometric-driven)
    # by owner and a foreign or absent id folds into an inactive / no-session
    # result. The path session_id is not an ownership token and is not consulted.
    try:
        while True:
            msg = await receive_command(ws)
            if msg is None:
                continue
            action = msg.get("action")
            db = _session_factory()
            try:
                svc = _persisted(db)

                if action == "start":
                    target = msg.get("target", "stress_reduction")
                    try:
                        session = svc.start(target, user_id)
                    except UnknownHealingTargetError as exc:
                        await ws.send_json({"type": "error", "msg": str(exc)})
                        continue
                    await ws.send_json(
                        {
                            "type": "started",
                            "session_id": session.session_id,
                            "target": session.target.value,
                        }
                    )

                elif action == "update":
                    dt = msg.get("dt", 0.01)
                    bio = msg.get("biometric_coherence", 0.0)
                    # The comparisons refuse NaN too, and a whole number that no float can hold.
                    if (
                        isinstance(dt, bool)
                        or not isinstance(dt, int | float)
                        or not 0.0 < dt <= 60.0
                    ):
                        await ws.send_json(
                            {"type": "error", "msg": "dt must be finite and in (0, 60]"}
                        )
                        continue
                    if (
                        isinstance(bio, bool)
                        or not isinstance(bio, int | float)
                        or not 0.0 <= bio <= 1.0
                    ):
                        await ws.send_json(
                            {
                                "type": "error",
                                "msg": "biometric_coherence must be finite and in [0, 1]",
                            }
                        )
                        continue
                    manual = "biometric_coherence" in msg
                    refusal = biometric_choice_refusal_reason(user_id) if manual else None
                    if refusal is not None:
                        await ws.send_json(biometric_choice_required_frame(refusal))
                        continue
                    step = svc.update(float(dt), float(bio), user_id)
                    result = with_provenance(step, manual=manual)
                    await ws.send_json({"type": "state", **result})

                elif action == "stop":
                    summary = svc.stop(user_id)
                    await ws.send_json({"type": "stopped", **summary})

                elif action == "status":
                    s = svc.get(user_id)
                    if s is None:
                        await ws.send_json({"type": "status", "active": False})
                    else:
                        await ws.send_json(
                            {
                                "type": "status",
                                "active": True,
                                "phi": round(s.phi, 4),
                                "theurgic_mode": s.theurgic_mode,
                            }
                        )

                else:
                    await ws.send_json({"type": "error", "msg": f"unknown action: {action}"})
            finally:
                db.close()

    except WebSocketDisconnect:
        pass
