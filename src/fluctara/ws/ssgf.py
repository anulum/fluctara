# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Ssgf
"""SSGF WebSocket endpoint — real-time geometry evolution streaming."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from fluctara.scpn.ssgf import SSGFBridge
from fluctara.ws.auth import authenticate_ws

router = APIRouter()


@router.websocket("/ws/ssgf")
async def ssgf_stream(ws: WebSocket) -> None:
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return
    bridge: SSGFBridge | None = None

    try:
        while True:
            msg = await ws.receive_json()
            action = msg.get("action")

            if action == "init":
                try:
                    bridge = SSGFBridge(
                        n=msg.get("n", 16),
                        lr_z=msg.get("lr_z", 0.01),
                        n_micro=msg.get("n_micro", 10),
                        noise_amp=msg.get("noise_amp", 0.02),
                        pgbo_enabled=msg.get("pgbo_enabled", True),
                        seed=msg.get("seed", 42),
                    )
                except ValueError as exc:
                    await ws.send_json({"type": "error", "msg": str(exc)})
                    continue
                await ws.send_json(
                    {
                        "type": "initialized",
                        "r_global": bridge.r_global,
                        "step_count": bridge.step_count,
                    }
                )

            elif action == "step":
                if bridge is None:
                    await ws.send_json({"type": "error", "msg": "not initialized"})
                    continue
                n_outer = msg.get("n_outer", 1)
                logs = bridge.step(n_outer)
                for log in logs:
                    await ws.send_json({"type": "ssgf_step_log", "data": asdict(log)})
                await ws.send_json(
                    {
                        "type": "step_complete",
                        "steps": len(logs),
                        "audio_mapping": bridge.audio_mapping(),
                    }
                )

            elif action == "audio":
                if bridge is None:
                    await ws.send_json({"type": "error", "msg": "not initialized"})
                    continue
                await ws.send_json({"type": "audio_mapping", "data": bridge.audio_mapping()})

            elif action == "reset":
                bridge = None
                await ws.send_json({"type": "reset"})

            else:
                await ws.send_json({"type": "error", "msg": f"unknown action: {action}"})

    except WebSocketDisconnect:
        pass
