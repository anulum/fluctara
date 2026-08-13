# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Scpn
"""SCPN WebSocket endpoint — real-time UPDE phase evolution streaming."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from fluctara.scpn.bridge import SCPNBridge
from fluctara.ws.auth import authenticate_ws

router = APIRouter()


def _positive_integer(message: dict[str, object], name: str, default: int) -> int:
    value = message.get(name, default)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer")
    return value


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
                try:
                    bridge = SCPNBridge(
                        dt=msg.get("dt", 0.01),
                        field_pressure=msg.get("field_pressure", 0.1),
                        noise_amplitude=msg.get("noise_amplitude", 0.05),
                        initial_theta=msg.get("initial_theta"),
                    )
                except (TypeError, ValueError) as exc:
                    await ws.send_json({"type": "error", "msg": str(exc)})
                    continue
                await ws.send_json({"type": "initialized"})

            elif action == "step":
                if bridge is None:
                    await ws.send_json({"type": "error", "msg": "not initialized"})
                    continue
                try:
                    snap = bridge.step(_positive_integer(msg, "n_steps", 1))
                except ValueError as exc:
                    await ws.send_json({"type": "error", "msg": str(exc)})
                    continue
                await ws.send_json({"type": "upde_snapshot", "data": asdict(snap)})
                await ws.send_json({"type": "audio_mapping", "data": bridge.audio_mapping()})

            elif action == "run":
                if bridge is None:
                    await ws.send_json({"type": "error", "msg": "not initialized"})
                    continue
                try:
                    total = _positive_integer(msg, "n_steps", 100)
                    emit_every = _positive_integer(msg, "emit_every", 10)
                except ValueError as exc:
                    await ws.send_json({"type": "error", "msg": str(exc)})
                    continue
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
                try:
                    sec = bridge.evaluate_sec(msg.get("dt", 0.01))
                except (TypeError, ValueError) as exc:
                    await ws.send_json({"type": "error", "msg": str(exc)})
                    continue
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
