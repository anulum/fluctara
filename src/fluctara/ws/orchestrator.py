# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Orchestrator
"""WebSocket endpoint for autonomous session orchestrator."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from fluctara.api.v1.deps import MAX_LIST_LIMIT
from fluctara.api.v1.loop_plan import end_rules_with_plan
from fluctara.api.v1.privacy import biometric_choice_refusal_reason
from fluctara.closedloop.raw_packet import RawPacketRejected, refuse_unusable_packet
from fluctara.devices.errors import DeviceNotIntegratedError
from fluctara.sessions.models import SessionGoal, StartSessionRequest
from fluctara.sessions.orchestrator import (
    CGM_READING_REFUSED,
    SESSION_START_UNAVAILABLE,
    CgmReadingRejected,
    SessionOrchestrator,
    SessionSafetyUnavailable,
    SessionStateConflict,
)
from fluctara.sessions.registry import orchestrator_for
from fluctara.ws.auth import authenticate_ws, biometric_choice_required_frame
from fluctara.ws.command_frames import receive_command

router = APIRouter()
logger = logging.getLogger(__name__)


def _first_problem(exc: ValidationError) -> str:
    """Name the first invalid start field and why, without echoing the whole payload."""
    error = exc.errors()[0]
    field = ".".join(str(part) for part in error["loc"])
    return f"{field}: {error['msg']}"


def _start(orch: SessionOrchestrator, msg: dict[str, Any]) -> dict[str, Any]:
    """Validate the start fields and open the session, or say why it cannot start."""
    goal_str = msg.get("goal", "relax")
    try:
        goal = SessionGoal(goal_str)
    except ValueError:
        return {"type": "error", "msg": f"Unknown goal: {goal_str}"}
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
        return {"type": "error", "msg": _first_problem(exc)}
    try:
        result = orch.start(config)
    except SessionSafetyUnavailable as exc:
        logger.warning(
            "session start refused: safety subsystem unavailable: %s",
            ", ".join(exc.subsystems),
        )
        return {"type": "error", "msg": SESSION_START_UNAVAILABLE}
    except (SessionStateConflict, DeviceNotIntegratedError) as exc:
        return {"type": "error", "msg": str(exc)}
    except RuntimeError as exc:
        logger.warning("session start unavailable: %s", exc)
        return {"type": "error", "msg": SESSION_START_UNAVAILABLE}
    return {"type": "session_started", **result}


def _telemetry(orch: SessionOrchestrator, msg: dict[str, Any]) -> dict[str, Any]:
    """Return the newest telemetry events, at most ``MAX_LIST_LIMIT``."""
    n = msg.get("n", 50)
    if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= MAX_LIST_LIMIT:
        return {
            "type": "error",
            "msg": f"telemetry.n must be an integer from 1 to {MAX_LIST_LIMIT}",
        }
    return {"type": "telemetry", "events": orch.telemetry(n)}


def _tick(orch: SessionOrchestrator, user_id: str, msg: dict[str, Any]) -> dict[str, Any]:
    """Advance the session; readings in the message need the biometric choice."""
    data = msg.get("data", {})
    if not isinstance(data, dict):
        return {"type": "error", "msg": "tick.data must be an object"}
    if data:
        refusal = biometric_choice_refusal_reason(user_id)
        if refusal is not None:
            return biometric_choice_required_frame(refusal)
    end_rules_with_plan(user_id, orch.coordinator)
    try:
        refuse_unusable_packet(data)
        event = orch.tick(data)
    except CgmReadingRejected:
        return {"type": "error", "msg": CGM_READING_REFUSED}
    except RawPacketRejected as exc:
        return {"type": "error", "msg": exc.detail}
    if event:
        return {"type": "tick_result", **event}
    return {"type": "tick_result", "state": orch.state.value}


def _reply(user_id: str, msg: dict[str, Any]) -> dict[str, Any]:
    """Resolve the current session and run its blocking operations on one worker."""
    orch = orchestrator_for(user_id)
    action = msg.get("action")
    if action == "start":
        return _start(orch, msg)
    if action == "abort":
        return {"type": "session_aborted", **orch.abort()}
    if action == "status":
        return {"type": "status", **orch.status()}
    if action == "telemetry":
        return _telemetry(orch, msg)
    if action == "tick":
        return _tick(orch, user_id, msg)
    return {"type": "error", "msg": f"unknown action: {action}"}


@router.websocket("/ws/orchestrator")
async def orchestrator_stream(ws: WebSocket) -> None:
    """Run start, abort, status, telemetry and tick actions on the caller's own orchestrator.

    The session belongs to the account that opened the socket; no other account can see or
    abort it. An invalid start field or an unknown goal answers an error frame and keeps the
    socket open; so do a frame that is not a JSON object, a telemetry ``n`` that is not an
    integer from 1 to 200 and a tick ``data`` that is not an object (since 2026-11-24; before,
    they ended the socket). The orchestrator is resolved for every message, so a withdrawn
    biometric choice, which drops it, also ends the session an open socket drives. A tick with data
    carries the caller's readings and needs the ``PUR-BIOMETRIC`` choice; without it the
    socket answers the shared ``biometric_choice_required`` frame and stays open.
    """
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return

    try:
        while True:
            msg = await receive_command(ws)
            # Await each reply before receiving the next command on this socket.
            reply = await run_in_threadpool(_reply, user_id, msg)
            await ws.send_json(reply)
    except WebSocketDisconnect:
        pass
