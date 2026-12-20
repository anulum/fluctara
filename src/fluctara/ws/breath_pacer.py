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
from typing import TYPE_CHECKING

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from fluctara.api.v1.privacy import biometric_choice_refusal_reason
from fluctara.protocols.breath_pacer import BreathPacer
from fluctara.protocols.breath_pacer_compat import get_breath_pacer_compat_service
from fluctara.ws.auth import BIOMETRIC_CHOICE_REQUIRED as BIOMETRIC_CHOICE_REQUIRED
from fluctara.ws.auth import authenticate_ws, biometric_choice_required_frame

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

router = APIRouter()

_engine: BreathPacer | None = None


def forget_socket_readings(user_id: str, db: Session) -> int:
    """Drop the heart-beat data the socket engine holds for ``user_id``; returns how many.

    The engine lives in process memory, so ``db`` is not needed, and it is not created when
    no socket ever used it.
    """
    del db
    if _engine is None:
        return 0
    return _engine.forget_readings(user_id)


def erase_user_data(user_id: str) -> int:
    """Remove the account's legacy socket sessions and resonance tests if present."""
    return _engine.erase_user(user_id) if _engine is not None else 0


def _get_engine() -> BreathPacer:
    """Return the process-wide pacer, creating it on the first request."""
    global _engine
    if _engine is None:
        _engine = BreathPacer()
    return _engine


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
            msg = await ws.receive_json()
            action = msg.get("action")

            if action == "start":
                pattern_id = msg.get("pattern_id", "coherence")
                duration_min = msg.get("duration_min", 10)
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

            elif action == "hrv":
                refusal = biometric_choice_refusal_reason(user_id)
                if refusal is not None:
                    await ws.send_json(biometric_choice_required_frame(refusal))
                    continue
                rr_intervals = msg.get("rr_intervals_ms", [])
                coherence = engine.add_hrv(session_id, rr_intervals, owner=user_id)
                await ws.send_json({"type": "coherence", "value": coherence})

            elif action == "stop":
                summary = engine.stop_session(session_id, owner=user_id)
                await ws.send_json({"type": "stopped", **summary})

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

            elif action == "resonance_hrv":
                refusal = biometric_choice_refusal_reason(user_id)
                if refusal is not None:
                    await ws.send_json(biometric_choice_required_frame(refusal))
                    continue
                test_id = msg.get("test_id", "")
                rr_intervals = msg.get("rr_intervals_ms", [])
                result = engine.add_resonance_hrv(test_id, rr_intervals, owner=user_id)
                await ws.send_json({"type": "resonance_hrv", **result})

            elif action == "resonance_advance":
                test_id = msg.get("test_id", "")
                result = engine.advance_resonance_test(test_id, owner=user_id)
                await ws.send_json({"type": "resonance_advance", **result})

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

    service = get_breath_pacer_compat_service()

    try:
        while True:
            # A session is streamable only by the account that created it; a foreign
            # or unknown id folds into the same "not found" (get_session_state is
            # owner-scoped), so one caller cannot tap another's live HRV coherence.
            state = service.get_session_state(session_id, user_id)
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
