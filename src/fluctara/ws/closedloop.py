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

import asyncio
import math
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from fluctara.api.v1.loop_plan import loop_refusal, remember_paid_loop
from fluctara.api.v1.plan_access import plan_frame
from fluctara.api.v1.privacy import biometric_choice_refusal_reason
from fluctara.biometrics.demo_signals import simulated_rr_interval, synthetic_eeg_frame
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.closedloop.provider import get_coordinator, get_demo_coordinator
from fluctara.closedloop.raw_packet import RawPacketRejected, refuse_unusable_packet
from fluctara.ws.auth import biometric_choice_required_frame
from fluctara.ws.command_frames import receive_command
from fluctara.ws.sensor_socket import SensorAccount
from fluctara.ws.socket_sensors import SocketSensors

router = APIRouter()


async def _offload[**P, R](fn: Callable[P, R], /, *args: P.args, **kwargs: P.kwargs) -> R:
    """Run blocking coordinator or mirror work off the asyncio event loop."""
    return await asyncio.to_thread(fn, *args, **kwargs)


def _configure_and_start_coord(coord: ClosedLoopCoordinator) -> int:
    """Configure native engines and start the coordinator in a worker thread."""
    from fluctara.biometrics.processing import BiometricsAnalyzer, ClosedLoopController

    coord.configure(loop_engine=ClosedLoopController(), bio=BiometricsAnalyzer())
    coord.start()
    return coord.command_generation


def _stop_coord(coord: ClosedLoopCoordinator) -> int:
    """Stop the coordinator and return its updated command generation."""
    coord.stop()
    return coord.command_generation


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
    """Convert a non-boolean number to a finite float or raise the supplied refusal type."""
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
    """Parse every binding before committing the compiled bridge and reporting its digest."""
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
    bindings: list[tuple[str, int, ChannelProjectionConfig]] = []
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
        config = ChannelProjectionConfig(
            mode=_parse_mode(raw_mode),
            center_hz=center_hz,
            transport_latency_s=lat_s,
            transport_jitter_s=jit_s,
            kuramoto_obs_idx=obs_idx,
        )
        bindings.append((stream_id, ch_idx, config))

    artifact = KuramotoProtocolCompiler.compile(objective=objective, seed=seed_raw)
    coord.attach_kuramoto(CompiledKuramotoBridge(artifact), bindings=tuple(bindings))
    return {
        "type": "kuramoto_attached",
        "program_sha256": artifact.program_sha256,
        "observation_channel_count": int(artifact.payload["observation_channel_count"]),
    }


async def _send_frequency_update(
    ws: WebSocket,
    event: dict[str, Any],
    coord: ClosedLoopCoordinator | None = None,
    *,
    include_generation: bool = False,
) -> bool:
    """Tell the client the new target when an adaptation event moved it.

    When backed by a coordinator with a command generation (mirrored multi-process
    state or explicit generation protocol), enforces a pre-dispatch cancellation
    fence and a post-send revocation check so a remote stop committed in the
    post-local-apply/pre-dispatch window suppresses ``frequency_update`` and a
    concurrent stop during socket send immediately emits a revoking ``stopped``
    frame.
    """
    has_event_gen = isinstance(event.get("command_generation"), int) and not isinstance(
        event.get("command_generation"), bool
    )
    fenced = coord is not None and (has_event_gen or include_generation)
    expected_gen = (
        int(event["command_generation"])
        if has_event_gen
        else (coord.command_generation if coord is not None else 0)
    )
    if fenced and coord is not None:
        allowed, cur_gen = await _offload(coord.verify_command_delivery, expected_gen)
        if not allowed:
            await ws.send_json(
                {
                    "type": "stopped",
                    "command_generation": cur_gen,
                    "suppressed_generation": expected_gen,
                    "reason": "remote_stop",
                }
            )
            return False
    new_hz = _adjusted_frequency(str(event["action"]))
    if new_hz is None:
        return False
    payload: dict[str, Any] = {
        "type": "frequency_update",
        "target_hz": new_hz,
        "timestamp": event.get("timestamp"),
        "evs_score": event.get("evs_score"),
    }
    if fenced:
        payload["command_generation"] = expected_gen
    await ws.send_json(payload)
    if fenced and coord is not None:
        still_allowed, post_gen = await _offload(coord.verify_command_delivery, expected_gen)
        if not still_allowed:
            await ws.send_json(
                {
                    "type": "stopped",
                    "command_generation": post_gen,
                    "revoked_generation": expected_gen,
                    "reason": "stopped_during_dispatch",
                }
            )
            return False
    return True


async def _dispatch_adaptation(
    ws: WebSocket,
    coord: ClosedLoopCoordinator,
    event: dict[str, Any],
    *,
    include_generation: bool = False,
    extra: dict[str, Any] | None = None,
) -> None:
    """Fence and send an adaptation event followed by any frequency update."""
    has_event_gen = isinstance(event.get("command_generation"), int) and not isinstance(
        event.get("command_generation"), bool
    )
    fenced = has_event_gen or include_generation
    expected_gen = int(event["command_generation"]) if has_event_gen else coord.command_generation
    if fenced:
        allowed, cur_gen = await _offload(coord.verify_command_delivery, expected_gen)
        if not allowed:
            await ws.send_json(
                {
                    "type": "stopped",
                    "command_generation": cur_gen,
                    "suppressed_generation": expected_gen,
                    "reason": "remote_stop",
                }
            )
            return
    adaptation_msg: dict[str, Any] = {"type": "adaptation", "event": event}
    if extra:
        adaptation_msg.update(extra)
    if fenced:
        adaptation_msg["command_generation"] = expected_gen
    await ws.send_json(adaptation_msg)
    await _send_frequency_update(ws, event, coord, include_generation=include_generation)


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


async def _start_choice(
    ws: WebSocket, user_id: str, msg: dict[str, Any]
) -> tuple[bool, bool] | None:
    """Read a ``start`` message: the demonstration loop or the own one, and the protocol.

    Returns ``(demo, command_generation)``, or None after an error frame. The own loop is
    the paid feature, so it asks for the plan; the demonstration is open to everybody.
    """
    demo = msg.get("demo", False)
    if not isinstance(demo, bool):
        await ws.send_json({"type": "error", "msg": "start.demo must be true or false"})
        return None
    generation = msg.get("command_generation", False)
    if not isinstance(generation, bool):
        await ws.send_json(
            {"type": "error", "msg": "start.command_generation must be true or false"}
        )
        return None
    refusal = None if demo else await plan_frame(ws, user_id)
    if refusal is not None:
        await ws.send_json(refusal)
        return None
    return demo, generation


def _acknowledge(coord: ClosedLoopCoordinator, msg: dict[str, Any]) -> dict[str, Any]:
    """Record the client's acknowledgement of a frequency command and return the answer to it."""
    generation = msg.get("command_generation")
    target_hz = msg.get("target_hz")
    command_id = msg.get("command_id")
    if isinstance(generation, bool) or not isinstance(generation, int) or generation < 0:
        return {
            "type": "error",
            "msg": "command_ack.command_generation must be a non-negative integer",
        }
    if command_id is not None and (
        isinstance(command_id, bool) or not isinstance(command_id, int) or command_id < 1
    ):
        return {"type": "error", "msg": "command_ack.command_id must be a positive integer"}
    if (
        isinstance(target_hz, bool)
        or not isinstance(target_hz, int | float)
        or not math.isfinite(float(target_hz))
        or float(target_hz) <= 0.0
    ):
        return {"type": "error", "msg": "command_ack.target_hz must be a positive number"}
    accepted, current = coord.record_command_ack(generation, float(target_hz))
    reply: dict[str, Any] = {
        "type": "command_ack",
        "accepted": accepted,
        "command_generation": current,
    }
    if command_id is not None:
        reply["command_id"] = command_id
    if accepted:
        reply["target_hz"] = float(target_hz)
    return reply


def _ingest_refusal(user_id: str, msg: dict[str, Any]) -> dict[str, Any] | None:
    """Return the frame that refuses an ``ingest`` message, or ``None`` when the loop takes it.

    The plan of a running loop is asked first, then the biometric choice for a message that
    carries a reading.
    """
    unpaid = loop_refusal(user_id)
    if unpaid is not None or not _carries_reading(msg):
        return unpaid
    withheld = biometric_choice_refusal_reason(user_id)
    return None if withheld is None else biometric_choice_required_frame(withheld)


@router.websocket("/ws/closedloop")
async def closedloop_stream(ws: WebSocket, user_id: SensorAccount = None) -> None:
    """Drive the caller's own closed loop, or a demonstration loop; the account owns both.

    The coordinator is resolved for every message, so a withdrawn biometric choice, which
    drops the account's own coordinator, also stops the loop an open socket drives. ``start``
    chooses the connection's loop: with ``demo: true`` the demonstration coordinator, fed only by
    ``demo_ingest``; otherwise the account's own, fed by ``ingest``. The own loop asks for the
    plan again while it runs (:func:`~fluctara.api.v1.loop_plan.loop_refusal`), so it ends with
    the membership.
    """
    if user_id is None:
        return

    demo = False
    generation_protocol = False
    sources = SocketSensors(user_id)
    try:
        while True:
            msg = await receive_command(ws)
            action = msg.get("action")
            if action == "start":
                choice = await _start_choice(ws, user_id, msg)
                if choice is None:
                    continue
                demo, generation_protocol = choice
            coord = await _offload(get_demo_coordinator if demo else get_coordinator, user_id)

            if action == "start":
                try:
                    # Configure both the adaptation engine and the biometrics
                    # engine so ingested HRV (and EEG) actually drive the rules.
                    start_gen = await _offload(_configure_and_start_coord, coord)
                except RuntimeError:
                    await ws.send_json({"type": "error", "msg": "Rust engine not available"})
                    continue
                if not demo:
                    remember_paid_loop(coord)
                if generation_protocol:
                    await ws.send_json({"type": "started", "command_generation": start_gen})
                else:
                    await ws.send_json({"type": "started"})

            elif action == "stop":
                stop_gen = await _offload(_stop_coord, coord)
                if generation_protocol:
                    await ws.send_json({"type": "stopped", "command_generation": stop_gen})
                else:
                    await ws.send_json({"type": "stopped"})

            elif action == "command_ack":
                await ws.send_json(await _offload(_acknowledge, coord, msg))

            elif action == "status":
                status_payload = await _offload(coord.status)
                await ws.send_json({"type": "status", **status_payload})

            elif action == "history":
                n = msg.get("n", 20)
                limit = ClosedLoopCoordinator.MAX_HISTORY
                if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= limit:
                    await ws.send_json(
                        {"type": "error", "msg": f"history.n must be an integer from 1 to {limit}"}
                    )
                    continue
                events = await _offload(coord.history, n)
                await ws.send_json({"type": "history", "events": events})

            elif action == "attach_kuramoto":
                from fluctara.devices.sensor_projector import SensorProjectorRefusalError
                from fluctara.scpn.kuramoto_compiler import CompiledKuramotoRefusalError

                try:
                    attached = await _offload(_attach_kuramoto_from_msg, coord, msg)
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
                    detached = await _offload(coord.unplug_sensor_stream, stream_id)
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
                    summary = await _offload(coord.sensor_bus_summary)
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
                event = await _offload(
                    coord.on_data,
                    {"hr_rr_ms": rr_ms, "eeg_channels": [synthetic_eeg_frame(step)]},
                )
                if event is None:
                    await ws.send_json(
                        {"type": "ingested", "event": None, "source": "synthetic", "rr_ms": rr_ms}
                    )
                    continue
                await _dispatch_adaptation(
                    ws,
                    coord,
                    event,
                    include_generation=generation_protocol,
                    extra={"source": "synthetic", "rr_ms": rr_ms},
                )

            elif action == "ingest" and demo:
                await ws.send_json(
                    {
                        "type": "error",
                        "msg": "a demonstration loop takes no readings; start without demo",
                    }
                )

            elif action == "ingest":
                refused = await _offload(_ingest_refusal, user_id, msg)
                if refused is not None:
                    await ws.send_json(refused)
                    continue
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
                    except ValidationError, ValueError, TypeError:
                        await ws.send_json({"type": "error", "msg": "invalid signal frame"})
                        continue
                    unplanned = await sources.refusal_beside(parsed_frame.source)
                    if unplanned is not None:
                        await ws.send_json({**unplanned, "stream_id": parsed_frame.stream_id})
                        continue
                    try:
                        outcome = await _offload(coord.ingest_sensor_frame, parsed_frame)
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
                    await _dispatch_adaptation(
                        ws,
                        coord,
                        event,
                        include_generation=generation_protocol,
                        extra={"projection": outcome["projection"]},
                    )
                else:
                    data = msg.get("data", {}) or {}
                    if not isinstance(data, dict):
                        await ws.send_json(
                            {"type": "error", "msg": "ingest.data must be an object"}
                        )
                        continue
                    try:
                        refuse_unusable_packet(data)
                    except RawPacketRejected as exc:
                        await ws.send_json({"type": "error", "msg": exc.detail})
                        continue
                    event = await _offload(coord.on_data, data)
                    if event is None:
                        await ws.send_json({"type": "ingested", "event": None})
                        continue
                    await _dispatch_adaptation(
                        ws,
                        coord,
                        event,
                        include_generation=generation_protocol,
                    )

            else:
                await ws.send_json({"type": "error", "msg": f"unknown action: {action}"})

    except WebSocketDisconnect:
        pass
