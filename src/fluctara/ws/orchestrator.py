# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""WebSocket endpoint for autonomous session orchestrator."""

from __future__ import annotations

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from fluctara.sessions.models import SessionGoal, StartSessionRequest
from fluctara.sessions.orchestrator import SessionOrchestrator
from fluctara.ws.auth import authenticate_ws

router = APIRouter()

_orchestrator: SessionOrchestrator | None = None


def _lazy_orchestrator() -> SessionOrchestrator:
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = SessionOrchestrator()
    return _orchestrator


@router.websocket("/ws/orchestrator")
async def orchestrator_stream(ws: WebSocket) -> None:
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return
    orch = _lazy_orchestrator()

    try:
        while True:
            msg = await ws.receive_json()
            action = msg.get("action")

            if action == "start":
                goal_str = msg.get("goal", "relax")
                try:
                    goal = SessionGoal(goal_str)
                except ValueError:
                    await ws.send_json({"type": "error", "msg": f"Unknown goal: {goal_str}"})
                    continue
                config = StartSessionRequest(
                    goal=goal,
                    protocol_id=msg.get("protocol_id"),
                    device_type=msg.get("device_type", "synthetic_eeg"),
                    baseline_duration_s=msg.get("baseline_duration_s", 30.0),
                    target_duration_s=msg.get("target_duration_s", 600.0),
                    cooldown_s=msg.get("cooldown_s", 30.0),
                )
                try:
                    result = orch.start(config)
                    await ws.send_json({"type": "session_started", **result})
                except RuntimeError as exc:
                    await ws.send_json({"type": "error", "msg": str(exc)})

            elif action == "abort":
                summary = orch.abort()
                await ws.send_json({"type": "session_aborted", **summary})

            elif action == "status":
                await ws.send_json({"type": "status", **orch.status()})

            elif action == "telemetry":
                n = msg.get("n", 50)
                await ws.send_json({"type": "telemetry", "events": orch.telemetry(n)})

            elif action == "tick":
                data = msg.get("data", {})
                event = orch.tick(data)
                if event:
                    await ws.send_json({"type": "tick_result", **event})
                else:
                    await ws.send_json({"type": "tick_result", "state": orch.state.value})

            else:
                await ws.send_json({"type": "error", "msg": f"unknown action: {action}"})

    except WebSocketDisconnect:
        pass
