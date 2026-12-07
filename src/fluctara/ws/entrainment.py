# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Entrainment
"""Entrainment WebSocket endpoint — real-time protocol phase streaming."""

from __future__ import annotations

import logging
import math

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from fluctara.entrainment.runner import ProtocolRunner, UnknownProtocolError
from fluctara.ws.auth import authenticate_ws

router = APIRouter()
logger = logging.getLogger(__name__)


@router.websocket("/ws/entrainment")
async def entrainment_stream(ws: WebSocket) -> None:
    """Authenticate the WebSocket client and stream protocol entrainment frames."""
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return
    engine: ProtocolRunner | None = None

    try:
        while True:
            msg: object = await ws.receive_json()
            if not isinstance(msg, dict):
                await ws.send_json({"type": "error", "msg": "message must be an object"})
                continue
            action = msg.get("action")

            if action == "start":
                protocol_id = msg.get("protocol_id", "instant_calm")
                if not isinstance(protocol_id, str):
                    await ws.send_json({"type": "error", "msg": "protocol_id must be a string"})
                    continue
                try:
                    engine = ProtocolRunner(protocol_id)
                except UnknownProtocolError as exc:
                    await ws.send_json({"type": "error", "msg": str(exc)})
                    continue
                except RuntimeError as exc:
                    # The diagnostic names build steps; the caller reads the REST sentence.
                    logger.warning("entrainment engine unavailable: %s", exc)
                    await ws.send_json({"type": "error", "msg": "Rust engine not available"})
                    continue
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
                if isinstance(dt_s, bool) or not isinstance(dt_s, int | float):
                    await ws.send_json(
                        {"type": "error", "msg": "dt_s must be finite and greater than zero"}
                    )
                    continue
                try:
                    finite_dt_s = float(dt_s)
                except OverflowError:
                    await ws.send_json(
                        {"type": "error", "msg": "dt_s must be finite and greater than zero"}
                    )
                    continue
                if not math.isfinite(finite_dt_s) or finite_dt_s <= 0.0:
                    await ws.send_json(
                        {"type": "error", "msg": "dt_s must be finite and greater than zero"}
                    )
                    continue
                engine.tick(finite_dt_s)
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
