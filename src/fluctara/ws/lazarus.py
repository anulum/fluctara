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

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from fluctara.coherencehealing.simulator import CoherenceHealingSimulator
from fluctara.ws.auth import authenticate_ws

router = APIRouter()

_engine: CoherenceHealingSimulator | None = None


def _get_engine() -> CoherenceHealingSimulator:
    global _engine
    if _engine is None:
        _engine = CoherenceHealingSimulator()
    return _engine


@router.websocket("/ws/lazarus/{session_id}")
async def lazarus_stream(ws: WebSocket, session_id: str) -> None:
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return

    # One process-global engine backs every socket, so each action is scoped to
    # the authenticated user: the engine keys the healing session (live Phi,
    # per-layer activation and epigenetic markers, all biometric-driven) by owner
    # and a foreign or absent id folds into an inactive / no-session result. The
    # path session_id is not an ownership token and is not consulted.
    engine = _get_engine()

    try:
        while True:
            msg = await ws.receive_json()
            action = msg.get("action")

            if action == "start":
                target = msg.get("target", "stress_reduction")
                session = engine.create_session(target, owner=user_id)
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
                result = engine.update(dt, bio, owner=user_id)
                await ws.send_json({"type": "state", **result})

            elif action == "stop":
                summary = engine.end_session(owner=user_id)
                await ws.send_json({"type": "stopped", **summary})

            elif action == "status":
                s = engine.session_of(user_id)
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

    except WebSocketDisconnect:
        pass
