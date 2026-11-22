# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closedloop
"""WebSocket endpoint for closed-loop adaptation events and live sensor-bus frames.

A connection drives either the account's own loop or, after ``start`` with ``demo: true``, a
separate demonstration loop fed by ``demo_ingest`` steps whose heart and brain signals the server
makes; a demonstration loop takes no readings.
"""

from __future__ import annotations

import math
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from fluctara.api.v1.privacy import biometric_choice_given
from fluctara.biometrics.demo_signals import simulated_rr_interval, synthetic_eeg_frame
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.closedloop.provider import get_coordinator, get_demo_coordinator
from fluctara.ws.auth import BIOMETRIC_CHOICE_REQUIRED, authenticate_ws

router = APIRouter()

DEMO_MAX_STEP = 10_000_000
"""Largest step number a ``demo_ingest`` message may name."""
DEMO_STEP_FIELDS = frozenset({"action", "coherence", "step"})
"""The only keys a ``demo_ingest`` message may carry."""


def _adjusted_frequency(action: str) -> float | None:
    """Return the new target of an ``adjust_frequency:<hz>`` action, else ``None``.

    The coordinator also reports ``no_action`` and ``switch_protocol:<id>``; neither
    carries a frequency, and a value that is not a finite number is not one either.
    """
    prefix = "adjust_frequency:"
    if not action.startswith(prefix):
        return None
    try:
        target = float(action[len(prefix) :])
    except ValueError:
        return None
    return target if math.isfinite(target) else None


def _finite_number(value: object, name: str, refusal_cls: type[ValueError]) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise refusal_cls(f"{name} must be a finite number")
    try:
        out = float(value)
    except OverflowError as exc:
        raise refusal_cls(f"{name} must be a finite number") from exc
    if not math.isfinite(out):
        raise refusal_cls(f"{name} must be a finite number")
    return out


def _attach_kuramoto_from_msg(
    coord: ClosedLoopCoordinator,
    msg: dict[str, Any],
) -> dict[str, Any]:
    from fluctara.devices.sensor_projector import (
        ChannelProjectionConfig,
        SensorProjectorRefusalError,
        _parse_mode,
    )
    from fluctara.scpn.bridge import CompiledKuramotoBridge
    from fluctara.scpn.kuramoto_compiler import (
        CompiledKuramotoRefusalError,
        KuramotoProtocolCompiler,
        ObjectiveLiteral,
    )

    raw_obj = msg.get("objective", "phase_synchronisation")
    if raw_obj not in ("phase_synchronisation", "cluster_desynchronisation"):
        raise CompiledKuramotoRefusalError(
            "objective must be phase_synchronisation or cluster_desynchronisation"
        )
    objective: ObjectiveLiteral = raw_obj
    seed_raw = msg.get("seed", 42)
    if isinstance(seed_raw, bool) or not isinstance(seed_raw, int) or seed_raw < 0:
        raise CompiledKuramotoRefusalError("seed must be a non-negative integer")
    artifact = KuramotoProtocolCompiler.compile(objective=objective, seed=seed_raw)
    bridge = CompiledKuramotoBridge(artifact)
    coord.attach_kuramoto(bridge)

    raw_bindings = msg.get("channel_bindings", [])
    if not isinstance(raw_bindings, list):
        raise SensorProjectorRefusalError("channel_bindings must be a list")
    for item in raw_bindings:
        if not isinstance(item, dict):
            raise SensorProjectorRefusalError("each channel binding must be an object")
        stream_id = item.get("stream_id")
        if not isinstance(stream_id, str) or not 1 <= len(stream_id) <= 128:
            raise SensorProjectorRefusalError("stream_id must contain 1 to 128 characters")
        ch_idx = item.get("channel_index", 0)
        if isinstance(ch_idx, bool) or not isinstance(ch_idx, int) or not 0 <= ch_idx <= 65_535:
            raise SensorProjectorRefusalError("channel_index must be an integer in 0..65535")
        raw_mode = item.get("mode", "auto")
        if not isinstance(raw_mode, str):
            raise SensorProjectorRefusalError("mode must be a string")
        raw_center = item.get("center_hz")
        center_hz = (
            None
            if raw_center is None
            else _finite_number(raw_center, "center_hz", SensorProjectorRefusalError)
        )
        lat_s = _finite_number(
            item.get("transport_latency_s", 0.0),
            "transport_latency_s",
            SensorProjectorRefusalError,
        )
        jit_s = _finite_number(
            item.get("transport_jitter_s", 0.0),
            "transport_jitter_s",
            SensorProjectorRefusalError,
        )
        raw_obs = item.get("kuramoto_obs_idx")
        obs_idx: int | None = None
        if raw_obs is not None:
            if isinstance(raw_obs, bool) or not isinstance(raw_obs, int):
                raise SensorProjectorRefusalError("kuramoto_obs_idx must be an integer in 0..63")
            obs_idx = raw_obs
        coord.configure_sensor_channel(
            stream_id,
            ch_idx,
            ChannelProjectionConfig(
                mode=_parse_mode(raw_mode),
                center_hz=center_hz,
                transport_latency_s=lat_s,
                transport_jitter_s=jit_s,
                kuramoto_obs_idx=obs_idx,
            ),
        )
    return {
        "type": "kuramoto_attached",
        "program_sha256": artifact.program_sha256,
        "observation_channel_count": int(artifact.payload["observation_channel_count"]),
    }


async def _send_frequency_update(ws: WebSocket, event: dict[str, Any]) -> None:
    """Tell the client the new target when an adaptation event moved it."""
    new_hz = _adjusted_frequency(str(event["action"]))
    if new_hz is None:
        return
    await ws.send_json(
        {
            "type": "frequency_update",
            "target_hz": new_hz,
            "timestamp": event.get("timestamp"),
            "evs_score": event.get("evs_score"),
        }
    )


def _demo_step_refusal(msg: dict[str, Any]) -> str | None:
    """Return why a ``demo_ingest`` message's settings are refused, or ``None`` when valid.

    Only ``coherence`` and ``step`` may accompany the action, so no reading can ride along.
    """
    extra = sorted(set(msg) - DEMO_STEP_FIELDS)
    if extra:
        return f"demo_ingest takes only coherence and step, not {', '.join(extra)}"
    coherence = msg.get("coherence")
    if (
        isinstance(coherence, bool)
        or not isinstance(coherence, int | float)
        or not math.isfinite(coherence)
        or not 0 <= coherence <= 1
    ):
        return "demo_ingest.coherence must be a number from 0 to 1"
    step = msg.get("step")
    if isinstance(step, bool) or not isinstance(step, int) or not 1 <= step <= DEMO_MAX_STEP:
        return f"demo_ingest.step must be an integer from 1 to {DEMO_MAX_STEP}"
    return None


def _carries_reading(msg: dict[str, Any]) -> bool:
    """Whether an own-loop ``ingest`` carries a reading: any frame, or non-empty data."""
    if msg.get("frame") is not None:
        return True
    data = msg.get("data")
    return bool(data)


@router.websocket("/ws/closedloop")
async def closedloop_stream(ws: WebSocket) -> None:
    """Drive the caller's own closed loop, or a demonstration loop; the account owns both.

    The coordinator is resolved for every message, so a withdrawn biometric choice, which
    drops the account's own coordinator, also stops the loop an open socket drives. ``start``
    chooses the connection's loop: with ``demo: true`` the demonstration coordinator, fed only by
    ``demo_ingest``; otherwise the account's own, fed by ``ingest``.
    """
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return

    demo = False
    try:
        while True:
            msg = await ws.receive_json()
            if not isinstance(msg, dict):
                await ws.send_json({"type": "error", "msg": "message must be an object"})
                continue
            action = msg.get("action")
            if action == "start":
                requested = msg.get("demo", False)
                if not isinstance(requested, bool):
                    await ws.send_json({"type": "error", "msg": "start.demo must be true or false"})
                    continue
                demo = requested
            coord = get_demo_coordinator(user_id) if demo else get_coordinator(user_id)

            if action == "start":
                try:
                    from fluctara.biometrics.processing import (
                        BiometricsAnalyzer,
                        ClosedLoopController,
                    )

                    # Configure both the adaptation engine and the biometrics
                    # engine so ingested HRV (and EEG) actually drive the rules.
                    coord.configure(loop_engine=ClosedLoopController(), bio=BiometricsAnalyzer())
                except RuntimeError:
                    await ws.send_json({"type": "error", "msg": "Rust engine not available"})
                    continue
                coord.start()
                await ws.send_json({"type": "started"})

            elif action == "stop":
                coord.stop()
                await ws.send_json({"type": "stopped"})

            elif action == "status":
                await ws.send_json({"type": "status", **coord.status()})

            elif action == "history":
                n = msg.get("n", 20)
                limit = ClosedLoopCoordinator.MAX_HISTORY
                if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= limit:
                    await ws.send_json(
                        {"type": "error", "msg": f"history.n must be an integer from 1 to {limit}"}
                    )
                    continue
                await ws.send_json({"type": "history", "events": coord.history(n)})

            elif action == "attach_kuramoto":
                from fluctara.devices.sensor_projector import SensorProjectorRefusalError
                from fluctara.scpn.kuramoto_compiler import CompiledKuramotoRefusalError

                try:
                    attached = _attach_kuramoto_from_msg(coord, msg)
                except (CompiledKuramotoRefusalError, SensorProjectorRefusalError) as exc:
                    await ws.send_json({"type": "error", "msg": str(exc)})
                    continue
                except RuntimeError:
                    await ws.send_json({"type": "error", "msg": "Rust engine not available"})
                    continue
                await ws.send_json(attached)

            elif action == "unplug_sensor":
                stream_id = msg.get("stream_id")
                if not isinstance(stream_id, str) or not 1 <= len(stream_id) <= 128:
                    await ws.send_json(
                        {"type": "error", "msg": "stream_id must contain 1 to 128 characters"}
                    )
                    continue
                try:
                    detached = coord.unplug_sensor_stream(stream_id)
                except RuntimeError:
                    await ws.send_json({"type": "error", "msg": "Rust engine not available"})
                    continue
                await ws.send_json(
                    {
                        "type": "sensor_unplugged",
                        "stream_id": stream_id,
                        "detached_kuramoto_slots": [item[0] for item in detached],
                    }
                )

            elif action == "sensor_summary":
                try:
                    summary = coord.sensor_bus_summary()
                except RuntimeError:
                    await ws.send_json({"type": "error", "msg": "Rust engine not available"})
                    continue
                await ws.send_json({"type": "sensor_summary", "data": summary})

            elif action == "demo_ingest":
                if not demo:
                    await ws.send_json(
                        {
                            "type": "error",
                            "msg": "demo_ingest needs a demonstration loop (start with demo: true)",
                        }
                    )
                    continue
                refusal = _demo_step_refusal(msg)
                if refusal is not None:
                    await ws.send_json({"type": "error", "msg": refusal})
                    continue
                step = int(msg["step"])
                rr_ms = simulated_rr_interval(float(msg["coherence"]), step)
                event = coord.on_data(
                    {"hr_rr_ms": rr_ms, "eeg_channels": [synthetic_eeg_frame(step)]}
                )
                if event is None:
                    await ws.send_json(
                        {"type": "ingested", "event": None, "source": "synthetic", "rr_ms": rr_ms}
                    )
                    continue
                await ws.send_json(
                    {"type": "adaptation", "event": event, "source": "synthetic", "rr_ms": rr_ms}
                )
                await _send_frequency_update(ws, event)

            elif action == "ingest" and demo:
                await ws.send_json(
                    {
                        "type": "error",
                        "msg": "a demonstration loop takes no readings; start without demo",
                    }
                )

            elif (
                action == "ingest" and _carries_reading(msg) and not biometric_choice_given(user_id)
            ):
                await ws.send_json(BIOMETRIC_CHOICE_REQUIRED)

            elif action == "ingest":
                if "frame" in msg and msg["frame"] is not None:
                    from fluctara.contracts.frames import SignalFrame
                    from fluctara.devices.sensor_projector import SensorProjectorRefusalError

                    raw_frame = msg["frame"]
                    if not isinstance(raw_frame, dict):
                        await ws.send_json(
                            {"type": "error", "msg": "ingest.frame must be an object"}
                        )
                        continue
                    try:
                        parsed_frame = SignalFrame.model_validate(raw_frame)
                    except (ValidationError, ValueError, TypeError):
                        await ws.send_json({"type": "error", "msg": "invalid signal frame"})
                        continue
                    try:
                        outcome = coord.ingest_sensor_frame(parsed_frame)
                    except SensorProjectorRefusalError as exc:
                        await ws.send_json({"type": "error", "msg": str(exc)})
                        continue
                    except RuntimeError:
                        await ws.send_json({"type": "error", "msg": "Rust engine not available"})
                        continue
                    event = outcome["event"]
                    if event is None:
                        await ws.send_json(
                            {
                                "type": "ingested",
                                "event": None,
                                "admitted": outcome["admitted"],
                                "admission": outcome["admission"],
                                "reason": outcome["reason"],
                                "projection": outcome["projection"],
                            }
                        )
                        continue
                    await ws.send_json(
                        {
                            "type": "adaptation",
                            "event": event,
                            "projection": outcome["projection"],
                        }
                    )
                else:
                    data = msg.get("data", {}) or {}
                    if not isinstance(data, dict):
                        await ws.send_json(
                            {"type": "error", "msg": "ingest.data must be an object"}
                        )
                        continue
                    event = coord.on_data(data)
                    if event is None:
                        await ws.send_json({"type": "ingested", "event": None})
                        continue
                    await ws.send_json({"type": "adaptation", "event": event})

                await _send_frequency_update(ws, event)

            else:
                await ws.send_json({"type": "error", "msg": f"unknown action: {action}"})

    except WebSocketDisconnect:
        pass
