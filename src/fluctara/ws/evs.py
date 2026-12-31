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

Every number a frame carries is checked before the scorer sees it, and the scoring itself runs
in a thread, so one socket can neither exhaust the server's memory nor hold up its other
connections. The sockets of one account count towards the limit of
:mod:`fluctara.ws.sensor_socket`.
"""

from __future__ import annotations

import sys
import threading
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from fluctara.api.v1.privacy import biometric_choice_refusal_reason
from fluctara.biometrics.processing import EEG_SAMPLE_RATE_RANGE_HZ
from fluctara.evs.scorer import (
    ARTIFACT_THRESHOLD_UV_RANGE,
    MAX_BASELINE_SECONDS,
    MAX_BATCH_SAMPLES,
    UPDATE_INTERVAL_MS_RANGE,
    WINDOW_SECONDS_RANGE,
    EVSScorer,
)
from fluctara.ws.auth import biometric_choice_required_frame
from fluctara.ws.command_frames import receive_command
from fluctara.ws.sensor_socket import SensorAccount

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

router = APIRouter()

SAMPLE_RATE_REQUIRED: dict[str, str] = {
    "type": "error",
    "code": "sample_rate_required",
    "msg": "sample_rate is required (64–4096 Hz); call configure with an explicit sample_rate",
}

NOT_CONFIGURED: dict[str, str] = {"type": "error", "msg": "not configured"}

INVALID_VOLTAGES: dict[str, str] = {
    "type": "error",
    "code": "invalid_voltages",
    "msg": f"voltages must be a list of at most {MAX_BATCH_SAMPLES} finite numbers",
}

BASELINE_FULL: dict[str, str] = {
    "type": "error",
    "code": "baseline_full",
    "msg": f"a baseline holds at most {MAX_BASELINE_SECONDS} s; finalise it or start it again",
}

TARGET_RANGE_HZ = (0.1, 200.0)
"""Lowest and highest target frequency, in hertz."""

_NUMBERS: dict[str, tuple[tuple[float, float], str]] = {
    "sample_rate": (EEG_SAMPLE_RATE_RANGE_HZ, "Hz"),
    "window_seconds": (WINDOW_SECONDS_RANGE, "s"),
    "update_interval_ms": (UPDATE_INTERVAL_MS_RANGE, "ms"),
    "artifact_threshold_uv": (ARTIFACT_THRESHOLD_UV_RANGE, "µV"),
    "target_hz": (TARGET_RANGE_HZ, "Hz"),
}
"""The range and the unit of every number that a frame may carry."""


class _RefusedFrame(ValueError):
    """A frame carries a value outside its range; ``answer`` is what the client receives."""

    def __init__(self, answer: dict[str, str]) -> None:
        """Keep the frame that tells the client what is wrong."""
        super().__init__(answer["msg"])
        self.answer = answer


def _number(msg: dict[str, Any], name: str) -> float | None:
    """Return the number ``name`` of a frame, or None when the frame leaves it out."""
    raw = msg.get(name)
    if raw is None:
        return None
    (low, high), unit = _NUMBERS[name]
    # The comparison refuses NaN too, and a whole number that no float can hold.
    if isinstance(raw, bool) or not isinstance(raw, int | float) or not low <= raw <= high:
        raise _RefusedFrame(
            {
                "type": "error",
                "code": f"invalid_{name}",
                "msg": f"{name} must be a finite number from {low:g} to {high:g} {unit}",
            }
        )
    return float(raw)


def _is_voltage(value: object) -> bool:
    """Return whether ``value`` is a number that the scorer can take."""
    # The comparison refuses NaN and infinity too, and a whole number that no float can hold.
    return (
        isinstance(value, int | float)
        and not isinstance(value, bool)
        and abs(value) <= sys.float_info.max
    )


def _voltages(msg: dict[str, Any]) -> list[float]:
    """Return the voltages of a frame; a frame without them carries none."""
    raw = msg.get("voltages", [])
    if not isinstance(raw, list) or len(raw) > MAX_BATCH_SAMPLES or not all(map(_is_voltage, raw)):
        raise _RefusedFrame(INVALID_VOLTAGES)
    return [float(v) for v in raw]


def _configured(msg: dict[str, Any]) -> tuple[EVSScorer, dict[str, Any]]:
    """Build the scorer that a ``configure`` frame asks for, and the answer to the frame."""
    sample_rate = _number(msg, "sample_rate")
    if sample_rate is None:
        raise _RefusedFrame(SAMPLE_RATE_REQUIRED)
    window = _number(msg, "window_seconds")
    interval = _number(msg, "update_interval_ms")
    threshold = _number(msg, "artifact_threshold_uv")
    target_hz = _number(msg, "target_hz")
    scorer = EVSScorer(
        sample_rate=sample_rate,
        window_seconds=5.0 if window is None else window,
        update_interval_ms=500 if interval is None else round(interval),
        artifact_threshold_uv=150.0 if threshold is None else threshold,
    )
    if target_hz is not None:
        scorer.set_target(target_hz)
    return scorer, {"type": "configured", "target_hz": target_hz, "sample_rate": sample_rate}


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


async def _refused_choice(ws: WebSocket, user_id: str, state: _SocketState) -> bool:
    """Drop the scorer and tell the client when the account has not chosen the processing."""
    refusal = await run_in_threadpool(biometric_choice_refusal_reason, user_id)
    if refusal is None:
        return False
    state.scorer, state.session_start = None, None
    await ws.send_json(biometric_choice_required_frame(refusal))
    return True


async def _baseline_data(
    ws: WebSocket, user_id: str, state: _SocketState, msg: dict[str, Any]
) -> None:
    """Add the voltages of a ``baseline_data`` frame to the baseline being collected."""
    if await _refused_choice(ws, user_id, state):
        return
    if state.scorer is None:
        await ws.send_json(NOT_CONFIGURED)
        return
    voltages = _voltages(msg)
    if not await run_in_threadpool(state.scorer.add_baseline_samples, voltages):
        raise _RefusedFrame(BASELINE_FULL)
    await ws.send_json({"type": "baseline_data_received", "count": len(voltages)})


async def _samples(ws: WebSocket, user_id: str, state: _SocketState, msg: dict[str, Any]) -> None:
    """Score the voltages of a ``samples`` frame and send every snapshot they completed."""
    if await _refused_choice(ws, user_id, state):
        return
    scorer = state.scorer
    if scorer is None:
        await ws.send_json(NOT_CONFIGURED)
        return
    voltages = _voltages(msg)
    snapshots = await run_in_threadpool(scorer.add_samples, voltages)
    if state.scorer is not scorer:
        # The choice was withdrawn while the voltages were scored: nothing of them is sent.
        await ws.send_json(NOT_CONFIGURED)
        return
    for snap in snapshots:
        await ws.send_json({"type": "evs_snapshot", "data": snap})
    await ws.send_json(
        {"type": "batch_complete", "snapshots": len(snapshots), "samples": len(voltages)}
    )


async def _command(ws: WebSocket, user_id: str, state: _SocketState, msg: dict[str, Any]) -> None:
    """Carry out one command of the client and answer it."""
    action = msg.get("action")
    if action == "configure":
        state.scorer, answer = await run_in_threadpool(_configured, msg)
        await ws.send_json(answer)
    elif action == "baseline_data":
        await _baseline_data(ws, user_id, state, msg)
    elif action == "samples":
        await _samples(ws, user_id, state, msg)
    elif action == "reset":
        if state.scorer is not None:
            state.scorer.reset()
        state.session_start = None
        await ws.send_json({"type": "reset"})
    elif action in ("baseline_start", "start"):
        await _start(ws, state, msg)
    elif action in ("baseline_finalize", "stop"):
        await _finish(ws, state, msg)
    else:
        await ws.send_json({"type": "error", "msg": f"unknown action: {action}"})


async def _start(ws: WebSocket, state: _SocketState, msg: dict[str, Any]) -> None:
    """Begin the baseline or the scored session; both need a configured scorer."""
    if state.scorer is None:
        raise _RefusedFrame(SAMPLE_RATE_REQUIRED)
    if msg["action"] == "baseline_start":
        state.scorer.start_baseline()
        await ws.send_json({"type": "baseline_started"})
        return
    target_hz = _number(msg, "target_hz")
    if target_hz is not None:
        state.scorer.set_target(target_hz)
    state.session_start = time.monotonic()
    await ws.send_json({"type": "session_started"})


async def _finish(ws: WebSocket, state: _SocketState, msg: dict[str, Any]) -> None:
    """End the baseline or the scored session and send its result."""
    scorer = state.scorer
    if scorer is None:
        await ws.send_json(NOT_CONFIGURED)
        return
    if msg["action"] == "baseline_finalize":
        baseline = await run_in_threadpool(scorer.finalize_baseline)
        await ws.send_json(
            {
                "type": "baseline_finalized",
                "baseline": baseline,
                "baseline_report": scorer.last_baseline_report(),
            }
        )
        return
    started, state.session_start = state.session_start, None
    elapsed = 0.0 if started is None else time.monotonic() - started
    await ws.send_json({"type": "session_summary", "data": scorer.session_summary(elapsed)})


@router.websocket("/ws/evs")
async def evs_stream(ws: WebSocket, user_id: SensorAccount = None) -> None:
    """Score the caller's EEG voltages in real time on a scorer that lives as long as the socket.

    ``baseline_data`` and ``samples`` carry the caller's EEG voltages, so they need the explicit
    ``PUR-BIOMETRIC`` choice. Without it the socket answers the shared
    ``biometric_choice_required`` frame, drops the scorer with every voltage it already holds
    and stays open. Withdrawing the choice drops the scorer of an open socket at once.

    A number outside its range, or voltages that are none, are answered with an error frame;
    the scorer that was configured before stays as it is.
    """
    if user_id is None:
        return
    state = _register(user_id)

    try:
        while True:
            msg = await receive_command(ws)
            try:
                await _command(ws, user_id, state, msg)
            except _RefusedFrame as refused:
                await ws.send_json(refused.answer)
    except WebSocketDisconnect:
        pass
    finally:
        _unregister(user_id, state)
