# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Orchestrator
"""WebSocket endpoint for autonomous session orchestrator."""

from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from fluctara.api.v1.deps import MAX_LIST_LIMIT
from fluctara.api.v1.privacy import biometric_choice_refusal_reason
from fluctara.devices.errors import DeviceNotIntegratedError
from fluctara.sessions.models import SessionGoal, StartSessionRequest
from fluctara.sessions.orchestrator import (
    CGM_READING_REFUSED,
    SESSION_START_UNAVAILABLE,
    CgmReadingRejected,
    SessionSafetyUnavailable,
    SessionStateConflict,
)
from fluctara.sessions.registry import orchestrator_for
from fluctara.ws.auth import authenticate_ws, biometric_choice_required_frame

router = APIRouter()
logger = logging.getLogger(__name__)


def _first_problem(exc: ValidationError) -> str:
    """Name the first invalid start field and why, without echoing the whole payload."""
    error = exc.errors()[0]
    field = ".".join(str(part) for part in error["loc"])
    return f"{field}: {error['msg']}"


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
            msg = await ws.receive_json()
            if not isinstance(msg, dict):
                await ws.send_json({"type": "error", "msg": "message must be an object"})
                continue
            orch = await asyncio.to_thread(orchestrator_for, user_id)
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
                except SessionSafetyUnavailable as exc:
                    logger.warning(
                        "session start refused: safety subsystem unavailable: %s",
                        ", ".join(exc.subsystems),
                    )
                    await ws.send_json({"type": "error", "msg": SESSION_START_UNAVAILABLE})
                    continue
                except (SessionStateConflict, DeviceNotIntegratedError) as exc:
                    await ws.send_json({"type": "error", "msg": str(exc)})
                    continue
                except RuntimeError as exc:
                    logger.warning("session start unavailable: %s", exc)
                    await ws.send_json({"type": "error", "msg": SESSION_START_UNAVAILABLE})
                    continue
                await ws.send_json({"type": "session_started", **result})

            elif action == "abort":
                summary = orch.abort()
                await ws.send_json({"type": "session_aborted", **summary})

            elif action == "status":
                await ws.send_json({"type": "status", **orch.status()})

            elif action == "telemetry":
                n = msg.get("n", 50)
                if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= MAX_LIST_LIMIT:
                    await ws.send_json(
                        {
                            "type": "error",
                            "msg": f"telemetry.n must be an integer from 1 to {MAX_LIST_LIMIT}",
                        }
                    )
                    continue
                await ws.send_json({"type": "telemetry", "events": orch.telemetry(n)})

            elif action == "tick":
                data = msg.get("data", {})
                if not isinstance(data, dict):
                    await ws.send_json({"type": "error", "msg": "tick.data must be an object"})
                    continue
                if data:
                    refusal = biometric_choice_refusal_reason(user_id)
                    if refusal is not None:
                        await ws.send_json(biometric_choice_required_frame(refusal))
                        continue
                try:
                    event = orch.tick(data)
                except CgmReadingRejected:
                    await ws.send_json({"type": "error", "msg": CGM_READING_REFUSED})
                    continue
                if event:
                    await ws.send_json({"type": "tick_result", **event})
                else:
                    await ws.send_json({"type": "tick_result", "state": orch.state.value})

            else:
                await ws.send_json({"type": "error", "msg": f"unknown action: {action}"})

    except WebSocketDisconnect:
        pass
