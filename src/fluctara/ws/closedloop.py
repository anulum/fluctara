# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closedloop
"""WebSocket endpoint for closed-loop adaptation events."""

from __future__ import annotations

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.closedloop.provider import get_coordinator
from fluctara.ws.auth import authenticate_ws

router = APIRouter()


def _lazy_coordinator() -> ClosedLoopCoordinator:
    # Shared across REST / WS / orchestrator via the provider.
    return get_coordinator()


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
                    from fluctara.biometrics.processing import (
                        BiometricsAnalyzer,
                        ClosedLoopController,
                    )

                    # Configure both the adaptation engine and the biometrics
                    # engine so ingested HRV (and EEG) actually drive the rules.
                    coord.configure(loop_engine=ClosedLoopController(), bio=BiometricsAnalyzer())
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

            elif action == "ingest":
                data = msg.get("data", {}) or {}
                if not isinstance(data, dict):
                    await ws.send_json({"type": "error", "msg": "ingest.data must be an object"})
                    continue
                event = coord.on_data(data)
                if event is None:
                    await ws.send_json({"type": "ingested", "event": None})
                    continue
                await ws.send_json({"type": "adaptation", "event": event})
                action_str = event["action"]
                new_hz = float(action_str.removeprefix("adjust_frequency:"))
                await ws.send_json(
                    {
                        "type": "frequency_update",
                        "target_hz": new_hz,
                        "timestamp": event.get("timestamp"),
                        "evs_score": event.get("evs_score"),
                    }
                )

            else:
                await ws.send_json({"type": "error", "msg": f"unknown action: {action}"})

    except WebSocketDisconnect:
        pass
