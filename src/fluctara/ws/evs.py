# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""EVS WebSocket endpoint — real-time entrainment verification scoring."""

from __future__ import annotations

import time

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from fluctara.evs.engine import EVSEngine
from fluctara.ws.auth import authenticate_ws

router = APIRouter()


@router.websocket("/ws/evs")
async def evs_stream(ws: WebSocket) -> None:
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return
    engine: EVSEngine | None = None
    session_start: float | None = None

    try:
        while True:
            msg = await ws.receive_json()
            action = msg.get("action")

            if action == "configure":
                engine = EVSEngine(
                    sample_rate=msg.get("sample_rate", 256.0),
                    window_seconds=msg.get("window_seconds", 5.0),
                    update_interval_ms=msg.get("update_interval_ms", 500),
                )
                target_hz = msg.get("target_hz")
                if target_hz is not None:
                    engine.set_target(target_hz)
                await ws.send_json({"type": "configured", "target_hz": target_hz})

            elif action == "baseline_start":
                if engine is None:
                    engine = EVSEngine()
                engine.start_baseline()
                await ws.send_json({"type": "baseline_started"})

            elif action == "baseline_data":
                if engine is None:
                    await ws.send_json({"type": "error", "msg": "not configured"})
                    continue
                voltages = msg.get("voltages", [])
                for v in voltages:
                    engine.add_baseline_sample(v)
                await ws.send_json({"type": "baseline_data_received", "count": len(voltages)})

            elif action == "baseline_finalize":
                if engine is None:
                    await ws.send_json({"type": "error", "msg": "not configured"})
                    continue
                bp = engine.finalize_baseline()
                await ws.send_json({"type": "baseline_finalized", "baseline": bp})

            elif action == "start":
                if engine is None:
                    engine = EVSEngine()
                target_hz = msg.get("target_hz")
                if target_hz is not None:
                    engine.set_target(target_hz)
                session_start = time.monotonic()
                await ws.send_json({"type": "session_started"})

            elif action == "samples":
                if engine is None:
                    await ws.send_json({"type": "error", "msg": "not configured"})
                    continue
                voltages = msg.get("voltages", [])
                snapshots = engine.add_samples(voltages)
                for snap in snapshots:
                    await ws.send_json({"type": "evs_snapshot", "data": snap})
                await ws.send_json(
                    {
                        "type": "batch_complete",
                        "snapshots": len(snapshots),
                        "samples": len(voltages),
                    }
                )

            elif action == "stop":
                if engine is None:
                    await ws.send_json({"type": "error", "msg": "not configured"})
                    continue
                elapsed = 0.0
                if session_start is not None:
                    elapsed = time.monotonic() - session_start
                summary = engine.session_summary(elapsed)
                await ws.send_json({"type": "session_summary", "data": summary})
                session_start = None

            elif action == "reset":
                if engine is not None:
                    engine.reset()
                session_start = None
                await ws.send_json({"type": "reset"})

            else:
                await ws.send_json({"type": "error", "msg": f"unknown action: {action}"})

    except WebSocketDisconnect:
        pass
