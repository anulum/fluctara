# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evs
"""EVS WebSocket endpoint — real-time entrainment verification scoring.

Each open socket keeps its scorer and session clock in a :class:`_SocketState` registered per
account, so withdrawing ``PUR-BIOMETRIC`` clears the voltages of every open socket at once
(:func:`forget_socket_scorers`), not only at the socket's next readings.
"""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from fluctara.api.v1.privacy import biometric_choice_refusal_reason
from fluctara.biometrics.processing import EEG_SAMPLE_RATE_RANGE_HZ
from fluctara.evs.scorer import EVSScorer
from fluctara.ws.auth import authenticate_ws, biometric_choice_required_frame

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

router = APIRouter()

SAMPLE_RATE_REQUIRED: dict[str, str] = {
    "type": "error",
    "code": "sample_rate_required",
    "msg": "sample_rate is required (64–4096 Hz); call configure with an explicit sample_rate",
}


def _parse_sample_rate(raw: object) -> float | dict[str, str]:
    """Validate an explicit ``sample_rate`` from ``configure``, returning float or error frame."""
    if raw is None:
        return SAMPLE_RATE_REQUIRED
    low, high = EEG_SAMPLE_RATE_RANGE_HZ
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return {
            "type": "error",
            "code": "invalid_sample_rate",
            "msg": f"sample_rate must be a finite number from {low:g} to {high:g} Hz",
        }
    rate = float(raw)
    if not math.isfinite(rate) or not low <= rate <= high:
        return {
            "type": "error",
            "code": "invalid_sample_rate",
            "msg": f"sample_rate must be a finite number from {low:g} to {high:g} Hz",
        }
    return rate


@dataclass(eq=False)
class _SocketState:
    """One open socket's scorer, holding the EEG voltages it received, and its session clock."""

    scorer: EVSScorer | None = None
    session_start: float | None = None


_open_sockets: dict[str, set[_SocketState]] = {}
_open_lock = threading.Lock()


def _register(user_id: str) -> _SocketState:
    """Record a new open socket of ``user_id`` and return its state."""
    state = _SocketState()
    with _open_lock:
        _open_sockets.setdefault(user_id, set()).add(state)
    return state


def _unregister(user_id: str, state: _SocketState) -> None:
    """Forget a closed socket's state; :func:`_register` recorded it when the socket opened."""
    with _open_lock:
        states = _open_sockets[user_id]
        states.discard(state)
        if not states:
            del _open_sockets[user_id]


def forget_socket_scorers(user_id: str, db: Session) -> int:
    """Drop the scorer of every open ``/ws/evs`` socket of ``user_id``; returns how many held one.

    The ``PUR-BIOMETRIC`` withdrawal calls this through
    :data:`fluctara.privacy.biometric_retention.BIOMETRIC_FORGETTERS`. The sockets stay open; a
    scorer action that follows answers ``not configured``. Everything lives in process memory,
    so ``db`` is not needed.
    """
    del db
    with _open_lock:
        states = list(_open_sockets.get(user_id, ()))
    held = 0
    for state in states:
        if state.scorer is not None:
            held += 1
        state.scorer, state.session_start = None, None
    return held


@router.websocket("/ws/evs")
async def evs_stream(ws: WebSocket) -> None:
    """Score the caller's EEG voltages in real time on a scorer that lives as long as the socket.

    ``baseline_data`` and ``samples`` carry the caller's EEG voltages, so they need the explicit
    ``PUR-BIOMETRIC`` choice. Without it the socket answers the shared
    ``biometric_choice_required`` frame, drops the scorer with every voltage it already holds
    and stays open. Withdrawing the choice drops the scorer of an open socket at once.
    """
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return
    state = _register(user_id)

    try:
        while True:
            msg = await ws.receive_json()
            action = msg.get("action")

            if action == "configure":
                parsed_rate = _parse_sample_rate(msg.get("sample_rate"))
                if isinstance(parsed_rate, dict):
                    await ws.send_json(parsed_rate)
                    continue
                state.scorer = EVSScorer(
                    sample_rate=parsed_rate,
                    window_seconds=msg.get("window_seconds", 5.0),
                    update_interval_ms=msg.get("update_interval_ms", 500),
                    artifact_threshold_uv=msg.get("artifact_threshold_uv", 150.0),
                )
                target_hz = msg.get("target_hz")
                if target_hz is not None:
                    state.scorer.set_target(target_hz)
                await ws.send_json(
                    {"type": "configured", "target_hz": target_hz, "sample_rate": parsed_rate}
                )

            elif action == "baseline_start":
                if state.scorer is None:
                    await ws.send_json(SAMPLE_RATE_REQUIRED)
                    continue
                state.scorer.start_baseline()
                await ws.send_json({"type": "baseline_started"})

            elif action == "baseline_data":
                refusal = biometric_choice_refusal_reason(user_id)
                if refusal is not None:
                    state.scorer, state.session_start = None, None
                    await ws.send_json(biometric_choice_required_frame(refusal))
                    continue
                if state.scorer is None:
                    await ws.send_json({"type": "error", "msg": "not configured"})
                    continue
                voltages = msg.get("voltages", [])
                for v in voltages:
                    state.scorer.add_baseline_sample(v)
                await ws.send_json({"type": "baseline_data_received", "count": len(voltages)})

            elif action == "baseline_finalize":
                if state.scorer is None:
                    await ws.send_json({"type": "error", "msg": "not configured"})
                    continue
                bp = state.scorer.finalize_baseline()
                report = state.scorer.last_baseline_report()
                await ws.send_json(
                    {
                        "type": "baseline_finalized",
                        "baseline": bp,
                        "baseline_report": report,
                    }
                )

            elif action == "start":
                if state.scorer is None:
                    await ws.send_json(SAMPLE_RATE_REQUIRED)
                    continue
                target_hz = msg.get("target_hz")
                if target_hz is not None:
                    state.scorer.set_target(target_hz)
                state.session_start = time.monotonic()
                await ws.send_json({"type": "session_started"})

            elif action == "samples":
                refusal = biometric_choice_refusal_reason(user_id)
                if refusal is not None:
                    state.scorer, state.session_start = None, None
                    await ws.send_json(biometric_choice_required_frame(refusal))
                    continue
                if state.scorer is None:
                    await ws.send_json({"type": "error", "msg": "not configured"})
                    continue
                voltages = msg.get("voltages", [])
                snapshots = state.scorer.add_samples(voltages)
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
                if state.scorer is None:
                    await ws.send_json({"type": "error", "msg": "not configured"})
                    continue
                elapsed = 0.0
                if state.session_start is not None:
                    elapsed = time.monotonic() - state.session_start
                summary = state.scorer.session_summary(elapsed)
                await ws.send_json({"type": "session_summary", "data": summary})
                state.session_start = None

            elif action == "reset":
                if state.scorer is not None:
                    state.scorer.reset()
                state.session_start = None
                await ws.send_json({"type": "reset"})

            else:
                await ws.send_json({"type": "error", "msg": f"unknown action: {action}"})

    except WebSocketDisconnect:
        pass
    finally:
        _unregister(user_id, state)
