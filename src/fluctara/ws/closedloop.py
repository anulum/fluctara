# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""WebSocket endpoint for closed-loop adaptation events."""

from __future__ import annotations

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.ws.auth import authenticate_ws

router = APIRouter()

_coordinator: ClosedLoopCoordinator | None = None


def _lazy_coordinator() -> ClosedLoopCoordinator:
    global _coordinator
    if _coordinator is None:
        _coordinator = ClosedLoopCoordinator()
    return _coordinator


@router.websocket("/ws/closedloop")
async def closedloop_stream(ws: WebSocket) -> None:
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return
    coord = _lazy_coordinator()

    try:
        while True:
            msg = await ws.receive_json()
            action = msg.get("action")

            if action == "start":
                try:
                    from fluctara.biometrics.engine import ClosedLoopEngine

                    loop = ClosedLoopEngine()
                    coord.configure(loop_engine=loop)
                except RuntimeError:
                    await ws.send_json({"type": "error", "msg": "Rust engine not available"})
                    continue
                coord.start()
                await ws.send_json({"type": "started"})

            elif action == "stop":
                coord.stop()
                await ws.send_json({"type": "stopped"})

            elif action == "status":
                await ws.send_json({"type": "status", **coord.status()})

            elif action == "history":
                n = msg.get("n", 20)
                await ws.send_json({"type": "history", "events": coord.history(n)})

            else:
                await ws.send_json({"type": "error", "msg": f"unknown action: {action}"})

    except WebSocketDisconnect:
        pass
