# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Breath Pacer WebSocket
"""Breath pacer WebSocket — real-time phase streaming with HRV coherence."""

from __future__ import annotations

import asyncio
from contextlib import suppress
from functools import partial
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from fluctara.api.v1._breath_choice import PacerChoiceRequired, pacer_choice
from fluctara.first_use import made_once
from fluctara.privacy.score_retention import score_write
from fluctara.protocols.breath_pacer import PATTERNS, BreathPacer
from fluctara.protocols.breath_pacer_compat import get_breath_pacer_compat_service
from fluctara.ws.auth import BIOMETRIC_CHOICE_REQUIRED as BIOMETRIC_CHOICE_REQUIRED
from fluctara.ws.auth import authenticate_ws, biometric_choice_required_frame
from fluctara.ws.command_frames import receive_command

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

router = APIRouter()

#: The longest session in minutes, as on the REST route.
MAX_SESSION_MIN = 60

_engine: BreathPacer | None = None


def forget_socket_readings(user_id: str, db: Session) -> int:
    """Drop the heart-beat data the socket engine holds for ``user_id``; returns how many.

    The engine lives in process memory, so ``db`` is not needed, and it is not created when
    no socket ever used it.
    """
    del db
    if _engine is None:
        return 0
    with score_write(user_id, False):
        return _engine.forget_readings(user_id)


def erase_user_data(user_id: str) -> int:
    """Remove the account's legacy socket sessions and resonance tests if present."""
    return _engine.erase_user(user_id) if _engine is not None else 0


@made_once
def _get_engine() -> BreathPacer:
    """Return the process-wide pacer, creating it on the first request."""
    global _engine
    if _engine is None:
        _engine = BreathPacer()
    return _engine


def _start_refusal(pattern_id: object, duration_min: object) -> str | None:
    """Say why a session cannot start with these fields, or return None when it can."""
    if not isinstance(pattern_id, str) or pattern_id not in PATTERNS:
        return f"pattern_id must be one of: {', '.join(sorted(PATTERNS))}"
    if (
        isinstance(duration_min, bool)
        or not isinstance(duration_min, int | float)
        or not 0 < duration_min <= MAX_SESSION_MIN
    ):
        return f"duration_min must be a number above 0 and at most {MAX_SESSION_MIN}"
    return None


def _measurement(
    engine: BreathPacer, user: str, session_id: str, action: str, msg: dict[str, Any]
) -> dict[str, Any]:
    """Check and mutate a native window off the event loop, before sending its frame."""
    test_id = msg.get("test_id", "")
    if not isinstance(test_id, str):
        return {"type": "error", "msg": "test_id must be a string"}
    align = (
        partial(engine.align_test_choice, test_id, user)
        if action.startswith("resonance_")
        else partial(engine.align_session_choice, session_id, user)
    )
    try:
        with pacer_choice(user, align, scoring=action in ("hrv", "resonance_hrv")):
            beats = msg.get("rr_intervals_ms", [])
            if action == "hrv":
                return {"type": "coherence", "value": engine.add_hrv(session_id, beats, owner=user)}
            if action == "stop":
                return {"type": "stopped", **engine.stop_session(session_id, owner=user)}
            if action == "resonance_hrv":
                return {"type": action, **engine.add_resonance_hrv(test_id, beats, owner=user)}
            return {"type": action, **engine.advance_resonance_test(test_id, owner=user)}
    except PacerChoiceRequired as exc:
        return biometric_choice_required_frame(exc.reason)


def _phase_state(session_id: str, owner: str) -> dict[str, Any] | None:
    """Refresh consent before every phase or completion frame on a long-lived stream."""
    service = get_breath_pacer_compat_service()
    with pacer_choice(owner, partial(service.align_session_choice, session_id, owner)):
        return service.get_session_state(session_id, owner)


@router.websocket("/ws/breath-pacer/{session_id}")
async def breath_pacer_stream(ws: WebSocket, session_id: str) -> None:
    """Stream breath pacing updates for an authenticated session."""
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return

    engine = _get_engine()

    # The engine is a single instance shared by every socket, so each call is
    # scoped to the authenticated account: a session or resonance test is
    # visible only to the user who created it, and a foreign or unknown id
    # folds into the same idle / not-found / no-active-test result — nobody can
    # read, tamper with or stop another user's session by its id.
    try:
        while True:
            msg = await receive_command(ws)
            if msg is None:
                continue
            action = msg.get("action")

            if action == "start":
                pattern_id = msg.get("pattern_id", "coherence")
                duration_min = msg.get("duration_min", 10)
                refusal = _start_refusal(pattern_id, duration_min)
                if refusal is not None:
                    await ws.send_json({"type": "error", "msg": refusal})
                    continue
                session = engine.create_session(pattern_id, duration_min, user_id, owner=user_id)
                await ws.send_json(
                    {
                        "type": "started",
                        "session_id": session.session_id,
                        "pattern_id": session.pattern_id,
                        "phases": [list(phase) for phase in session.phases],
                        "duration_s": session.duration_s,
                    }
                )

            elif action == "phase":
                phase = engine.get_phase(session_id, owner=user_id)
                await ws.send_json({"type": "phase", **phase})

            elif action in ("hrv", "stop", "resonance_hrv", "resonance_advance"):
                frame = await run_in_threadpool(
                    _measurement, engine, user_id, session_id, action, msg
                )
                await ws.send_json(frame)

            elif action == "patterns":
                patterns = engine.get_patterns()
                await ws.send_json(
                    {
                        "type": "patterns",
                        "patterns": {
                            k: {"desc": v["desc"], "freq_hz": v["freq_hz"]}
                            for k, v in patterns.items()
                        },
                    }
                )

            elif action == "resonance_start":
                test = engine.start_resonance_test(owner=user_id)
                await ws.send_json(
                    {
                        "type": "resonance_started",
                        "test_id": test.test_id,
                        "frequencies": test.frequencies,
                    }
                )

            else:
                await ws.send_json({"type": "error", "msg": f"unknown action: {action}"})

    except WebSocketDisconnect:
        pass


@router.websocket("/api/v2/breath-pacer/ws/{session_id}")
async def breath_pacer_compat_stream(ws: WebSocket, session_id: str) -> None:
    """Serve the compatibility format for breath pacing updates."""
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return

    try:
        while True:
            # A session is streamable only by the account that created it; a foreign
            # or unknown id folds into the same "not found" (get_session_state is
            # owner-scoped), so one caller cannot tap another's live HRV coherence.
            state = await run_in_threadpool(_phase_state, session_id, user_id)
            if state is None:
                await ws.send_json({"error": "Session not found"})
                break

            if not state.get("is_active", False):
                await ws.send_json(
                    {
                        "type": "session_complete",
                        "summary": state.get("summary", {}),
                    }
                )
                break

            await ws.send_json(
                {
                    "type": "phase_update",
                    "phase": state["current_phase"],
                    "progress": state["phase_progress"],
                    "coherence": state["coherence"],
                    "cycle_count": state["cycle_count"],
                    "elapsed_seconds": state["elapsed_seconds"],
                    "remaining_seconds": state["remaining_seconds"],
                    "user_id": user_id,
                }
            )
            # The stream has no client commands, but it must still consume the
            # ASGI disconnect frame. A bounded receive keeps the 20 Hz cadence
            # while letting the server release a closed socket immediately.
            with suppress(TimeoutError):
                await asyncio.wait_for(ws.receive_text(), timeout=0.05)
    except WebSocketDisconnect:
        pass
