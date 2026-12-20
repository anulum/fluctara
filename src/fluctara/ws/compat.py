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

router = APIRouter()

_BIOMETRICS: dict[str, dict[str, Any]] = {}
_ADAPTATION: dict[str, dict[str, Any]] = {}
_AUDIO: dict[str, dict[str, Any]] = {}


def _now() -> str:
    """Return a UTC timestamp for a socket event."""
    return datetime.now(UTC).isoformat()


def _client_key(user_id: str, client_id: str | None) -> str:
    """Partition compat session state by the authenticated subject.

    ``client_id`` is a client-chosen path segment (``/ws/biometrics/{client_id}``
    and its siblings). It may namespace several sessions for the *same* user, but
    it is always scoped under ``user_id`` so it can never address another
    authenticated user's biometric, adaptation, or audio state. Without this a
    shared ``client_id`` collapses two users onto one state bucket — cross-user
    read and overwrite of health-adjacent data. The user id is length-prefixed so
    the ``(user_id, client_id)`` split is unambiguous even if a client encodes the
    delimiter inside ``client_id``.
    """
    if not client_id:
        return user_id
    return f"{len(user_id)}:{user_id}\x1f{client_id}"


def _owned_key(key: str, user_id: str) -> bool:
    """Say whether partition ``key`` belongs to ``user_id`` (see :func:`_client_key`)."""
    return key == user_id or key.startswith(f"{len(user_id)}:{user_id}\x1f")


def _owned_partitions(store: dict[str, dict[str, Any]], user_id: str) -> int:
    """Count the caller's own partitions; other accounts' sessions are not disclosed."""
    return sum(1 for key in store if _owned_key(key, user_id))


def _connections(user_id: str) -> dict[str, int]:
    """Return how many biometric, adaptation and audio sessions the caller holds."""
    return {
        "biometrics": _owned_partitions(_BIOMETRICS, user_id),
        "adaptation": _owned_partitions(_ADAPTATION, user_id),
        "audio": _owned_partitions(_AUDIO, user_id),
    }


async def _receive_object(ws: WebSocket) -> dict[str, Any] | None:
    """Return the next message, answering one that is not a JSON object instead."""
    try:
        message = await ws.receive_json()
        # The decoder accepts NaN, overflowing exponents and unmatched
        # surrogates. Reject them before storing anything we cannot echo.
        json.dumps(message, allow_nan=False, ensure_ascii=False).encode("utf-8")
    except KeyError, TypeError, ValueError, RecursionError:
        message = None
    if not isinstance(message, dict):
        await ws.send_json({"type": "error", "msg": "message must be a JSON object"})
        return None
    action = message.get("action", message.get("type"))
    if not isinstance(action, str) or not action:
        await ws.send_json({"type": "error", "msg": "action must be a nonempty string"})
        return None
    message["action"] = action
    return message


async def _update_readings(ws: WebSocket, user_id: str, key: str, msg: dict[str, Any]) -> bool:
    """Check consent and both adaptation inputs before merging any reading."""
    refusal = biometric_choice_refusal_reason(user_id)
    if refusal is not None:
        await ws.send_json(biometric_choice_required_frame(refusal))
        return False
    payload = msg.get("data") or msg.get("biometrics") or {}
    if isinstance(payload, dict):
        for field in ("coherence", "stress_index"):
            value = payload.get(field, 0)
            if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value <= 1:
                await ws.send_json(
                    {"type": "error", "msg": f"{field} must be a number from 0 to 1"}
                )
                return False
        _BIOMETRICS.setdefault(key, {}).update(payload)
    return True


def forget_compat_readings(user_id: str, db: Session) -> int:
    """Drop the biometric values the compatibility sockets hold for ``user_id``.

    Heart rate, HRV, coherence and the adaptation derived from them, and the last
    biofeedback sent to the audio socket, live in process memory, so ``db`` is not
    needed. Audio parameters and adaptation timing stay. Returns how many were dropped.
    """
    del db
    removed = 0
    for key in [key for key in _BIOMETRICS if _owned_key(key, user_id)]:
        del _BIOMETRICS[key]
        removed += 1
    for store, field in ((_ADAPTATION, "adaptation"), (_AUDIO, "last_biofeedback")):
        for key, session in store.items():
            if _owned_key(key, user_id) and session.pop(field, None) is not None:
                removed += 1
    return removed


def _biometrics_payload(key: str, display_id: str) -> dict[str, Any]:
    """Read or initialize the account partition’s biometric state."""
    state = _BIOMETRICS.setdefault(
        key,
        {
            "heart_rate": 70,
            "hrv_rmssd": 50,
            "stress_index": 0.3,
            "coherence": 0.5,
            "readiness": 0.7,
            "adaptation_mode": "moderate",
        },
    )
    return {"client_id": display_id, "biometrics": state}


def _adaptation_payload(key: str, display_id: str) -> dict[str, Any]:
    """Derive recommendations from the partition’s latest accepted readings."""
    state = _ADAPTATION.setdefault(
        key,
        {
            "active": False,
            "preset_id": "default",
            "duration_minutes": 20,
            "elapsed_seconds": 0.0,
        },
    )
    biometrics = _biometrics_payload(key, display_id)["biometrics"]
    stress = float(biometrics.get("stress_index", 0.3))
    coherence = float(biometrics.get("coherence", 0.5))
    state["adaptation"] = {
        "recommended_intensity": round(
            max(0.1, min(1.0, 0.75 - stress * 0.3 + coherence * 0.2)), 2
        ),
        "recommended_beat_hz": round(max(1.0, 10.0 - stress * 3.0 + coherence * 2.0), 1),
        "quality": "good" if coherence >= 0.5 else "developing",
    }
    return {"client_id": display_id, "session": state, "biometrics": biometrics}


def _audio_payload(key: str, display_id: str) -> dict[str, Any]:
    """Read or initialize playback settings for this account partition."""
    state = _AUDIO.setdefault(
        key,
        {
            "connected_at": _now(),
            "mode": "single",
            "params": {"carrier": 432, "beat": 10, "volume": 0.5, "waveform": "sine"},
            "multi_carriers": [],
            "is_playing": False,
            "scpn_target": None,
        },
    )
    return {"client_id": display_id, "session": state}


def _display_id(user_id: str, client_id: str | None) -> str:
    """Echo the client's own ``client_id`` (or the subject when none was given).

    The stored partition key is user-scoped (see :func:`_client_key`); the value
    echoed back is the raw id the client supplied, so the legacy frontend keeps
    seeing the identifier it sent rather than the internal composite key.
    """
    return client_id or user_id


async def _ws_biometrics(ws: WebSocket, client_id: str | None = None) -> None:
    """Serve authenticated reading updates and status requests."""
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return
    key = _client_key(user_id, client_id)
    display = _display_id(user_id, client_id)
    await ws.send_json({"type": "connected", **_biometrics_payload(key, display)})
    try:
        while True:
            msg = await _receive_object(ws)
            if msg is None:
                continue
            action = msg["action"]
            if action in {"status", "get_state"}:
                await ws.send_json({"type": "status", **_biometrics_payload(key, display)})
            elif action in {"update", "biometric_update"}:
                if not await _update_readings(ws, user_id, key, msg):
                    continue
                await ws.send_json(
                    {"type": "biometrics_update", **_biometrics_payload(key, display)}
                )
            elif action == "ping":
                await ws.send_json({"type": "pong", "timestamp": _now()})
            else:
                await ws.send_json({"type": "error", "msg": f"Unknown action: {action}"})
    except WebSocketDisconnect:
        return


async def _ws_adaptation(ws: WebSocket, client_id: str | None = None) -> None:
    """Handle session timing and consented samples for an adaptation client."""
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return
    key = _client_key(user_id, client_id)
    display = _display_id(user_id, client_id)
    await ws.send_json({"type": "connected", **_adaptation_payload(key, display)})
    try:
        while True:
            msg = await _receive_object(ws)
            if msg is None:
                continue
            action = msg["action"]
            if action in {"start", "start_session"}:
                session = _ADAPTATION.setdefault(key, {})
                session.update(
                    {
                        "active": True,
                        "preset_id": msg.get("preset_id", "default"),
                        "duration_minutes": msg.get("duration_minutes", 20),
                        "start_time": _now(),
                        "elapsed_seconds": 0.0,
                    }
                )
                await ws.send_json({"type": "session_started", **_adaptation_payload(key, display)})
            elif action in {"stop", "stop_session"}:
                session = _ADAPTATION.setdefault(key, {})
                session["active"] = False
                await ws.send_json({"type": "session_stopped", **_adaptation_payload(key, display)})
            elif action in {"status", "get_state"}:
                await ws.send_json({"type": "status", **_adaptation_payload(key, display)})
            elif action in {"biometric_update", "sample"}:
                if not await _update_readings(ws, user_id, key, msg):
                    continue
                await ws.send_json(
                    {"type": "adaptation_update", **_adaptation_payload(key, display)}
                )
            elif action == "tick":
                session = _ADAPTATION.setdefault(key, {})
                session["elapsed_seconds"] = float(session.get("elapsed_seconds", 0.0)) + 1.0
                await ws.send_json({"type": "tick_result", **_adaptation_payload(key, display)})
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


async def _ws_audio(ws: WebSocket, client_id: str | None = None) -> None:
    """Serve playback controls and consented feedback for an audio client."""
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return
    key = _client_key(user_id, client_id)
    display = _display_id(user_id, client_id)
    await ws.send_json({"type": "connected", **_audio_payload(key, display)})
    try:
        while True:
            msg = await _receive_object(ws)
            if msg is None:
                continue
            action = msg["action"]
            session = _AUDIO.setdefault(key, {})
            if action in {"set_params", "update_params"}:
                params = msg.get("params") or {}
                if isinstance(params, dict):
                    session["mode"] = "single"
                    session.setdefault("params", {}).update(params)
                    session["is_playing"] = bool(
                        params.get("playing", session.get("is_playing", False))
                    )
                await ws.send_json({"type": "params_updated", **_audio_payload(key, display)})
            elif action in {"set_multi_carrier", "multi_carrier"}:
                session["mode"] = "multi"
                session["multi_carriers"] = msg.get("carriers", [])
                session["scpn_target"] = msg.get("scpn_preset")
                session["is_playing"] = bool(msg.get("playing", True))
                await ws.send_json(
                    {"type": "multi_carrier_updated", **_audio_payload(key, display)}
                )
            elif action == "play_chakra":
                chakra_id = _chakra_id(msg)
                if chakra_id is None:
                    await ws.send_json({"type": "error", "msg": "chakra_id must be an integer"})
                    continue
                chakra_map = {
                    1: (256.0, 7.83),
                    2: (432.0, 8.0),
                    3: (528.0, 10.0),
                    4: (639.0, 10.0),
                    5: (741.0, 7.0),
                    6: (852.0, 6.0),
                    7: (963.0, 4.0),
                }
                carrier, beat = chakra_map.get(chakra_id, (432.0, 10.0))
                session["mode"] = "single"
                session["params"] = {
                    "carrier": carrier,
                    "beat": beat,
                    "volume": 0.5,
                    "waveform": "sine",
                }
                session["scpn_target"] = f"chakra_{chakra_id}"
                session["is_playing"] = True
                await ws.send_json({"type": "chakra_playing", **_audio_payload(key, display)})
            elif action == "stop":
                session["is_playing"] = False
                await ws.send_json({"type": "stopped", **_audio_payload(key, display)})
            elif action in {"status", "get_state"}:
                await ws.send_json({"type": "state", **_audio_payload(key, display)})
            elif action == "biofeedback_update":
                refusal = biometric_choice_refusal_reason(user_id)
                if refusal is not None:
                    await ws.send_json(biometric_choice_required_frame(refusal))
                    continue
                biofeedback = msg.get("biofeedback", {})
                session["last_biofeedback"] = biofeedback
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
