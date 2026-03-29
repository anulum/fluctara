# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Entrainment WebSocket endpoint — real-time protocol phase streaming."""

from __future__ import annotations

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from fluctara.entrainment.engine import EntrainmentEngine
from fluctara.ws.auth import authenticate_ws

router = APIRouter()


@router.websocket("/ws/entrainment")
async def entrainment_stream(ws: WebSocket) -> None:
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return
    engine: EntrainmentEngine | None = None

    try:
        while True:
            msg = await ws.receive_json()
            action = msg.get("action")

            if action == "start":
                protocol_id = msg.get("protocol_id", "instant_calm")
                engine = EntrainmentEngine(protocol_id)
                engine.start()
                snap = engine.snapshot()
                await ws.send_json(
                    {
                        "type": "started",
                        "protocol_id": engine.protocol_id,
                        "name": engine.name,
                        "duration_s": engine.duration_s,
                        "snapshot": snap,
                    }
                )

            elif action == "tick":
                if engine is None:
                    await ws.send_json({"type": "error", "msg": "no active session"})
                    continue
                dt_s = msg.get("dt_s", 0.5)
                engine.tick(dt_s)
                snap = engine.snapshot()
                await ws.send_json(
                    {
                        "type": "phase_update",
                        "state": engine.state,
                        "progress": engine.progress,
                        "phase_name": engine.current_phase_name(),
                        "snapshot": snap,
                    }
                )

            elif action == "pause":
                if engine is None:
                    await ws.send_json({"type": "error", "msg": "no active session"})
                    continue
                engine.pause()
                await ws.send_json({"type": "paused"})

            elif action == "resume":
                if engine is None:
                    await ws.send_json({"type": "error", "msg": "no active session"})
                    continue
                engine.resume()
                await ws.send_json({"type": "resumed"})

            elif action == "stop":
                if engine is not None:
                    engine.stop()
                await ws.send_json(
                    {
                        "type": "stopped",
                        "state": engine.state if engine else "idle",
                    }
                )
                engine = None

            elif action == "snapshot":
                if engine is None:
                    await ws.send_json({"type": "error", "msg": "no active session"})
                    continue
                snap = engine.snapshot()
                await ws.send_json(
                    {
                        "type": "phase_update",
                        "state": engine.state,
                        "progress": engine.progress,
                        "phase_name": engine.current_phase_name(),
                        "snapshot": snap,
                    }
                )

            else:
                await ws.send_json({"type": "error", "msg": f"unknown action: {action}"})

    except WebSocketDisconnect:
        pass
