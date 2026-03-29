# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""SCPN WebSocket endpoint — real-time UPDE phase evolution streaming."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from fluctara.scpn.bridge import SCPNBridge
from fluctara.ws.auth import authenticate_ws

router = APIRouter()


@router.websocket("/ws/scpn")
async def scpn_stream(ws: WebSocket) -> None:
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return
    bridge: SCPNBridge | None = None

    try:
        while True:
            msg = await ws.receive_json()
            action = msg.get("action")

            if action == "init":
                bridge = SCPNBridge(
                    dt=msg.get("dt", 0.01),
                    field_pressure=msg.get("field_pressure", 0.1),
                    noise_amplitude=msg.get("noise_amplitude", 0.05),
                )
                await ws.send_json({"type": "initialized"})

            elif action == "step":
                if bridge is None:
                    await ws.send_json({"type": "error", "msg": "not initialized"})
                    continue
                n_steps = msg.get("n_steps", 1)
                snap = bridge.step(n_steps)
                await ws.send_json({"type": "upde_snapshot", "data": asdict(snap)})
                await ws.send_json({"type": "audio_mapping", "data": bridge.audio_mapping()})

            elif action == "run":
                if bridge is None:
                    await ws.send_json({"type": "error", "msg": "not initialized"})
                    continue
                total = msg.get("n_steps", 100)
                emit_every = msg.get("emit_every", 10)
                done = 0
                while done < total:
                    chunk = min(emit_every, total - done)
                    snap = bridge.step(chunk)
                    done += chunk
                    await ws.send_json({"type": "upde_snapshot", "data": asdict(snap)})
                await ws.send_json(
                    {
                        "type": "run_complete",
                        "total_steps": done,
                        "audio_mapping": bridge.audio_mapping(),
                    }
                )

            elif action == "sec":
                if bridge is None:
                    await ws.send_json({"type": "error", "msg": "not initialized"})
                    continue
                dt = msg.get("dt", 0.01)
                sec = bridge.evaluate_sec(dt)
                await ws.send_json({"type": "sec_snapshot", "data": asdict(sec)})

            elif action == "audio":
                if bridge is None:
                    await ws.send_json({"type": "error", "msg": "not initialized"})
                    continue
                await ws.send_json({"type": "audio_mapping", "data": bridge.audio_mapping()})

            elif action == "reset":
                if bridge is not None:
                    bridge.reset()
                await ws.send_json({"type": "reset"})

            else:
                await ws.send_json({"type": "error", "msg": f"unknown action: {action}"})

    except WebSocketDisconnect:
        pass
