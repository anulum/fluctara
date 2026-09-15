# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Orchestrator
"""WebSocket endpoint for autonomous session orchestrator."""

from __future__ import annotations

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from fluctara.sessions.models import SessionGoal, StartSessionRequest
from fluctara.sessions.orchestrator import SessionOrchestrator
from fluctara.ws.auth import authenticate_ws

router = APIRouter()


def _first_problem(exc: ValidationError) -> str:
    """Name the first invalid start field and why, without echoing the whole payload."""
    error = exc.errors()[0]
    field = ".".join(str(part) for part in error["loc"])
    return f"{field}: {error['msg']}"


_orchestrator: SessionOrchestrator | None = None


def _lazy_orchestrator() -> SessionOrchestrator:
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = SessionOrchestrator()
    return _orchestrator


@router.websocket("/ws/orchestrator")
async def orchestrator_stream(ws: WebSocket) -> None:
    """Run start, abort, status, telemetry and tick actions on the shared orchestrator.

    This orchestrator has no device manager: the signal is what the client sends in
    ``tick`` frames, and every session reports ``signal_source`` ``client_supplied``. An
    invalid start field or an unknown goal answers an error frame and keeps the socket open.
    """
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
                try:
                    config = StartSessionRequest(
                        goal=goal,
                        protocol_id=msg.get("protocol_id"),
                        device_type=msg.get("device_type", "synthetic_eeg"),
                        baseline_duration_s=msg.get("baseline_duration_s", 30.0),
                        target_duration_s=msg.get("target_duration_s", 600.0),
                        cooldown_s=msg.get("cooldown_s", 30.0),
                    )
                except ValidationError as exc:
                    await ws.send_json({"type": "error", "msg": _first_problem(exc)})
                    continue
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
