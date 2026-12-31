# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WebSocket Compatibility
"""Legacy CCW websocket aliases on top of the current WS stack.

Actions that carry biometric values (heart rate, HRV, coherence, biofeedback) need the
explicit ``PUR-BIOMETRIC`` choice, as the breath-pacer socket does, and withdrawing it
drops them through :func:`forget_compat_readings`.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from fluctara.api.v1.privacy import biometric_choice_refusal_reason
from fluctara.db.deps import Session
from fluctara.ws.auth import authenticate_ws, biometric_choice_required_frame
from fluctara.ws.kept_sessions import SESSION_BYTES, KeptSessions

router = APIRouter()

TOO_LARGE = f"a message and a session may hold at most {SESSION_BYTES} bytes"


def _now() -> str:
    """Return a UTC timestamp for a socket event."""
    return datetime.now(UTC).isoformat()


_biometrics = KeptSessions(
    lambda: {
        "heart_rate": 70,
        "hrv_rmssd": 50,
        "stress_index": 0.3,
        "coherence": 0.5,
        "readiness": 0.7,
        "adaptation_mode": "moderate",
    }
)
_adaptations = KeptSessions(
    lambda: {
        "active": False,
        "preset_id": "default",
        "duration_minutes": 20,
        "elapsed_seconds": 0.0,
    }
)
_audio = KeptSessions(
    lambda: {
        "connected_at": _now(),
        "mode": "single",
        "params": {"carrier": 432, "beat": 10, "volume": 0.5, "waveform": "sine"},
        "multi_carriers": [],
        "is_playing": False,
        "scpn_target": None,
    }
)


def _connections(user_id: str) -> dict[str, int]:
    """Return how many biometric, adaptation and audio sessions the caller keeps."""
    return {
        "biometrics": len(_biometrics.of_account(user_id)),
        "adaptation": len(_adaptations.of_account(user_id)),
        "audio": len(_audio.of_account(user_id)),
    }


async def _receive_object(ws: WebSocket) -> dict[str, Any] | None:
    """Return the next message, answering one that is not a JSON object instead."""
    try:
        message = await ws.receive_json()
        # The decoder accepts NaN, overflowing exponents and unmatched
        # surrogates. Reject them before storing anything we cannot echo.
        size = len(json.dumps(message, allow_nan=False, ensure_ascii=False).encode("utf-8"))
    except KeyError, TypeError, ValueError, RecursionError:
        message, size = None, 0
    if not isinstance(message, dict):
        await ws.send_json({"type": "error", "msg": "message must be a JSON object"})
        return None
    if size > SESSION_BYTES:
        await ws.send_json({"type": "error", "msg": TOO_LARGE})
        return None
    action = message.get("action", message.get("type"))
    if not isinstance(action, str) or not action:
        await ws.send_json({"type": "error", "msg": "action must be a nonempty string"})
        return None
    message["action"] = action
    return message


async def _change(
    ws: WebSocket,
    kept: KeptSessions,
    user_id: str,
    client_id: str | None,
    changes: dict[str, Any],
) -> bool:
    """Keep ``changes``, or tell the client that the session would grow too large."""
    if kept.change(user_id, client_id, changes):
        return True
    await ws.send_json({"type": "error", "msg": TOO_LARGE})
    return False


async def _update_readings(
    ws: WebSocket, user_id: str, client_id: str | None, msg: dict[str, Any]
) -> bool:
    """Check consent and both adaptation inputs before merging any reading."""
    refusal = biometric_choice_refusal_reason(user_id)
    if refusal is not None:
        await ws.send_json(biometric_choice_required_frame(refusal))
        return False
    payload = msg.get("data") or msg.get("biometrics") or {}
    if not isinstance(payload, dict):
        await ws.send_json({"type": "error", "msg": "data must be an object"})
        return False
    for field in ("coherence", "stress_index"):
        value = payload.get(field, 0)
        if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= 1:
            await ws.send_json({"type": "error", "msg": f"{field} must be a number from 0 to 1"})
            return False
    return await _change(ws, _biometrics, user_id, client_id, payload)


def forget_compat_readings(user_id: str, db: Session) -> int:
    """Drop the biometric values the compatibility sockets hold for ``user_id``.

    Heart rate, HRV, coherence and the adaptation derived from them, and the last
    biofeedback sent to the audio socket, live in process memory, so ``db`` is not
    needed. Audio parameters and adaptation timing stay. Returns how many were dropped.
    """
    del db
    removed = _biometrics.forget(user_id)
    for kept, field in ((_adaptations, "adaptation"), (_audio, "last_biofeedback")):
        for session in kept.of_account(user_id):
            if session.pop(field, None) is not None:
                removed += 1
    return removed


def _biometrics_payload(user_id: str, client_id: str | None) -> dict[str, Any]:
    """Return the biometric state of one client of the account."""
    return {
        "client_id": client_id or user_id,
        "biometrics": _biometrics.open(user_id, client_id),
    }


def _adaptation_payload(user_id: str, client_id: str | None) -> dict[str, Any]:
    """Derive recommendations from the latest accepted readings of the client."""
    state = _adaptations.open(user_id, client_id)
    readings = _biometrics_payload(user_id, client_id)
    stress = float(readings["biometrics"]["stress_index"])
    coherence = float(readings["biometrics"]["coherence"])
    state["adaptation"] = {
        "recommended_intensity": round(
            max(0.1, min(1.0, 0.75 - stress * 0.3 + coherence * 0.2)), 2
        ),
        "recommended_beat_hz": round(max(1.0, 10.0 - stress * 3.0 + coherence * 2.0), 1),
        "quality": "good" if coherence >= 0.5 else "developing",
    }
    return {**readings, "session": state}


def _audio_payload(user_id: str, client_id: str | None) -> dict[str, Any]:
    """Return the playback settings of one client of the account."""
    return {"client_id": client_id or user_id, "session": _audio.open(user_id, client_id)}


async def _ws_biometrics(ws: WebSocket, client_id: str | None = None) -> None:
    """Serve authenticated reading updates and status requests."""
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return
    await ws.send_json({"type": "connected", **_biometrics_payload(user_id, client_id)})
    try:
        while True:
            msg = await _receive_object(ws)
            if msg is None:
                continue
            action = msg["action"]
            if action in {"status", "get_state"}:
                await ws.send_json({"type": "status", **_biometrics_payload(user_id, client_id)})
            elif action in {"update", "biometric_update"}:
                if not await _update_readings(ws, user_id, client_id, msg):
                    continue
                await ws.send_json(
                    {"type": "biometrics_update", **_biometrics_payload(user_id, client_id)}
                )
            elif action == "ping":
                await ws.send_json({"type": "pong", "timestamp": _now()})
            else:
                await ws.send_json({"type": "error", "msg": f"Unknown action: {action}"})
    except WebSocketDisconnect:
        return


async def _start_adaptation(
    ws: WebSocket, user_id: str, client_id: str | None, msg: dict[str, Any]
) -> None:
    """Start the timing with the preset and the length that the client names."""
    started = {
        "active": True,
        "preset_id": msg.get("preset_id", "default"),
        "duration_minutes": msg.get("duration_minutes", 20),
        "start_time": _now(),
        "elapsed_seconds": 0.0,
    }
    if await _change(ws, _adaptations, user_id, client_id, started):
        await ws.send_json({"type": "session_started", **_adaptation_payload(user_id, client_id)})


async def _ws_adaptation(ws: WebSocket, client_id: str | None = None) -> None:
    """Handle session timing and consented samples for an adaptation client."""
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return
    await ws.send_json({"type": "connected", **_adaptation_payload(user_id, client_id)})
    try:
        while True:
            msg = await _receive_object(ws)
            if msg is None:
                continue
            action = msg["action"]
            if action in {"start", "start_session"}:
                await _start_adaptation(ws, user_id, client_id, msg)
            elif action in {"stop", "stop_session"}:
                _adaptations.open(user_id, client_id)["active"] = False
                await ws.send_json(
                    {"type": "session_stopped", **_adaptation_payload(user_id, client_id)}
                )
            elif action in {"status", "get_state"}:
                await ws.send_json({"type": "status", **_adaptation_payload(user_id, client_id)})
            elif action in {"biometric_update", "sample"}:
                if not await _update_readings(ws, user_id, client_id, msg):
                    continue
                await ws.send_json(
                    {"type": "adaptation_update", **_adaptation_payload(user_id, client_id)}
                )
            elif action == "tick":
                _adaptations.open(user_id, client_id)["elapsed_seconds"] += 1.0
                await ws.send_json(
                    {"type": "tick_result", **_adaptation_payload(user_id, client_id)}
                )
            elif action == "ping":
                await ws.send_json({"type": "pong", "timestamp": _now()})
            else:
                await ws.send_json({"type": "error", "msg": f"unknown action: {action}"})
    except WebSocketDisconnect:
        return


def _chakra_id(msg: dict[str, Any]) -> int | None:
    """Return the requested chakra number, or ``None`` when it is not an integer or integer text."""
    raw_id = msg.get("chakra_id", 4)
    if isinstance(raw_id, bool) or not isinstance(raw_id, int | str):
        return None
    try:
        return int(raw_id)
    except ValueError:
        return None


_CHAKRA_TONES = {
    1: (256.0, 7.83),
    2: (432.0, 8.0),
    3: (528.0, 10.0),
    4: (639.0, 10.0),
    5: (741.0, 7.0),
    6: (852.0, 6.0),
    7: (963.0, 4.0),
}
_PLAYBACK_ANSWERS = {
    "set_params": "params_updated",
    "update_params": "params_updated",
    "set_multi_carrier": "multi_carrier_updated",
    "multi_carrier": "multi_carrier_updated",
    "play_chakra": "chakra_playing",
    "stop": "stopped",
}


def _playback_changes(
    answer: str, msg: dict[str, Any], session: dict[str, Any]
) -> dict[str, Any] | str:
    """Return the settings that a playback command asks for, or why it cannot be followed."""
    if answer == "params_updated":
        params = msg.get("params") or {}
        if not isinstance(params, dict):
            return "params must be an object"
        return {
            "mode": "single",
            "params": {**session["params"], **params},
            "is_playing": bool(params.get("playing", session["is_playing"])),
        }
    if answer == "multi_carrier_updated":
        return {
            "mode": "multi",
            "multi_carriers": msg.get("carriers", []),
            "scpn_target": msg.get("scpn_preset"),
            "is_playing": bool(msg.get("playing", True)),
        }
    if answer == "stopped":
        return {"is_playing": False}
    chakra_id = _chakra_id(msg)
    if chakra_id is None:
        return "chakra_id must be an integer"
    carrier, beat = _CHAKRA_TONES.get(chakra_id, (432.0, 10.0))
    return {
        "mode": "single",
        "params": {"carrier": carrier, "beat": beat, "volume": 0.5, "waveform": "sine"},
        "scpn_target": f"chakra_{chakra_id}",
        "is_playing": True,
    }


async def _ws_audio(ws: WebSocket, client_id: str | None = None) -> None:
    """Serve playback controls and consented feedback for an audio client."""
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return
    await ws.send_json({"type": "connected", **_audio_payload(user_id, client_id)})
    try:
        while True:
            msg = await _receive_object(ws)
            if msg is None:
                continue
            action = msg["action"]
            session = _audio.open(user_id, client_id)
            if answer := _PLAYBACK_ANSWERS.get(action):
                changes = _playback_changes(answer, msg, session)
                if isinstance(changes, str):
                    await ws.send_json({"type": "error", "msg": changes})
                elif await _change(ws, _audio, user_id, client_id, changes):
                    await ws.send_json({"type": answer, **_audio_payload(user_id, client_id)})
            elif action in {"status", "get_state"}:
                await ws.send_json({"type": "state", **_audio_payload(user_id, client_id)})
            elif action == "biofeedback_update":
                refusal = biometric_choice_refusal_reason(user_id)
                if refusal is not None:
                    await ws.send_json(biometric_choice_required_frame(refusal))
                    continue
                biofeedback = msg.get("biofeedback", {})
                latest = {"last_biofeedback": biofeedback}
                if not await _change(ws, _audio, user_id, client_id, latest):
                    continue
                await ws.send_json(
                    {
                        "type": "adaptation_recommendation",
                        "biofeedback": biofeedback,
                        "session": session,
                    }
                )
            elif action == "ping":
                await ws.send_json({"type": "pong", "timestamp": _now()})
            else:
                await ws.send_json({"type": "error", "msg": f"Unknown action: {action}"})
    except WebSocketDisconnect:
        return


async def _ws_connections(ws: WebSocket) -> None:
    """List the caller’s retained partitions without opening another one."""
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return
    await ws.send_json({"type": "status", "user_id": user_id, "connections": _connections(user_id)})
    try:
        while True:
            msg = await _receive_object(ws)
            if msg is None:
                continue
            action = msg["action"]
            if action in {"status", "list"}:
                await ws.send_json({"type": "status", "connections": _connections(user_id)})
            elif action == "ping":
                await ws.send_json({"type": "pong", "timestamp": _now()})
            else:
                await ws.send_json({"type": "error", "msg": f"Unknown action: {action}"})
    except WebSocketDisconnect:
        return


@router.websocket("/ws/biometrics")
async def websocket_biometrics(ws: WebSocket) -> None:
    """Serve readings for the account’s default partition."""
    await _ws_biometrics(ws)


@router.websocket("/ws/biometrics/{client_id}")
async def websocket_biometrics_compat(ws: WebSocket, client_id: str) -> None:
    """Serve readings for a named client of the signed-in account."""
    await _ws_biometrics(ws, client_id)


@router.websocket("/ws/adaptation")
async def websocket_adaptation(ws: WebSocket) -> None:
    """Serve adaptation for the account’s default partition."""
    await _ws_adaptation(ws)


@router.websocket("/ws/adaptation/{client_id}")
async def websocket_adaptation_compat(ws: WebSocket, client_id: str) -> None:
    """Serve adaptation for a named client of the signed-in account."""
    await _ws_adaptation(ws, client_id)


@router.websocket("/ws/audio")
async def websocket_audio(ws: WebSocket) -> None:
    """Serve the signed-in account’s default playback session."""
    await _ws_audio(ws)


# The literal path is registered before ``/ws/audio/{client_id}``: routes match in
# order, so after it "sessions" would be taken for a client id and open an audio session.
@router.websocket("/ws/audio/sessions")
async def websocket_audio_sessions(ws: WebSocket) -> None:
    """List the caller's compatibility sessions, as ``/ws/connections`` does."""
    await _ws_connections(ws)


@router.websocket("/ws/audio/{client_id}")
async def websocket_audio_compat(ws: WebSocket, client_id: str) -> None:
    """Serve the audio socket for the caller's session named ``client_id``."""
    await _ws_audio(ws, client_id)


@router.websocket("/ws/simulate-biometrics")
async def websocket_simulate_biometrics(ws: WebSocket) -> None:
    """Use the simulate partition for the legacy simulation alias."""
    await _ws_biometrics(ws, "simulate")


@router.websocket("/ws/simulate-biometrics/{client_id}")
async def websocket_simulate_biometrics_compat(ws: WebSocket, client_id: str) -> None:
    """Use the supplied partition for the legacy simulation alias."""
    await _ws_biometrics(ws, client_id)


@router.websocket("/ws/connections")
async def websocket_connections(ws: WebSocket) -> None:
    """Report retained session counts for the authenticated account."""
    await _ws_connections(ws)
