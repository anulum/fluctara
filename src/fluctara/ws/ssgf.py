# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Connection-owned SSGF geometry streaming
"""Stream bounded compiled geometry with deliberate, fixed protocol refusals."""

from __future__ import annotations

from dataclasses import asdict

from anyio.to_thread import run_sync
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from fluctara.scpn.ssgf import SSGFBridge
from fluctara.scpn.ssgf_contract import (
    SSGF_COMMAND,
    SSGFCommand,
    SSGFInitCommand,
    SSGFRefusal,
    SSGFStepCommand,
    SSGFUnavailable,
)
from fluctara.ws.auth import authenticate_paid_ws

router = APIRouter()


async def _error(ws: WebSocket, code: str, message: str) -> None:
    """Send authored classification without reflecting request or exception text."""
    await ws.send_json({"type": "error", "code": code, "msg": message})


async def _dispatch(
    ws: WebSocket, command: SSGFCommand, bridge: SSGFBridge | None
) -> SSGFBridge | None:
    """Execute one validated action; return a replacement only after success."""
    if isinstance(command, SSGFInitCommand):
        candidate = await run_sync(
            lambda: SSGFBridge(
                n=command.n,
                lr_z=command.lr_z,
                n_micro=command.n_micro,
                noise_amp=command.noise_amp,
                pgbo_enabled=command.pgbo_enabled,
                seed=command.seed,
                apply_l16_weights=command.apply_l16_weights,
            )
        )
        await ws.send_json({"type": "initialized", **candidate.state()})
        return candidate
    if command.action == "reset":
        await ws.send_json({"type": "reset"})
        return None
    if bridge is None:
        await _error(ws, "not_initialized", "not initialized")
        return None
    if isinstance(command, SSGFStepCommand):
        result = await run_sync(bridge.advance, command.n_outer)
        for log in result["logs"]:
            await ws.send_json({"type": "ssgf_step_log", "data": asdict(log)})
        await ws.send_json(
            {
                "type": "step_complete",
                "steps": len(result["logs"]),
                "audio_mapping": result["audio_mapping"],
            }
        )
    elif command.action == "weights":
        await ws.send_json({"type": "l16_weights", "data": bridge.active_weights()})
    else:
        await ws.send_json({"type": "audio_mapping", "data": bridge.audio_mapping()})
    return bridge


@router.websocket("/ws/ssgf")
async def ssgf_stream(ws: WebSocket) -> None:
    """Own one transient engine per authenticated connection.

    Parameters
    ----------
    ws : WebSocket
        Actual socket authenticated by the shared cookie/token and epoch owners.

    Notes
    -----
    Request validation and authored work refusals preserve the previous engine.
    Disconnect/reconnect discards it. Unexpected exceptions reach the framework's
    generic failed-connection handling; they are never formatted into a frame.
    """
    if await authenticate_paid_ws(ws) is None:
        return
    bridge: SSGFBridge | None = None
    try:
        while True:
            try:
                command = SSGF_COMMAND.validate_json(await ws.receive_text())
                bridge = await _dispatch(ws, command, bridge)
            except ValidationError:
                await _error(ws, "invalid_request", "Invalid SSGF command; use documented bounds.")
            except SSGFRefusal as refusal:
                await _error(ws, refusal.code, refusal.message)
            except SSGFUnavailable:
                await _error(ws, "native_unavailable", "SSGF compiled engine is unavailable.")
    except WebSocketDisconnect:
        pass
