# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Devices
"""WebSocket endpoint for device control and real-time EEG/HR streaming."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import math
from threading import Lock
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from pydantic import ValidationError

from fluctara.api.v1.device_allowance import SensorSources
from fluctara.api.v1.privacy import (
    biometric_choice_given,
    biometric_choice_refusal_reason,
    device_choice_refusal_reason,
)
from fluctara.platform.waiting_threads import run_waiting
from fluctara.ws.auth import biometric_choice_required_frame, device_choice_required_frame
from fluctara.ws.device_samples import SampleQueue
from fluctara.ws.sensor_socket import SensorAccount
from fluctara.ws.socket_sensors import SocketSensors

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from fluctara.api.v1.devices import ConnectRequest
    from fluctara.contracts.frames import SignalFrame
    from fluctara.devices.catalog import DeviceType
    from fluctara.devices.orchestrator import DeviceOrchestrator

router = APIRouter()
logger = logging.getLogger(__name__)

_manager: DeviceOrchestrator | None = None
_MANAGER_LOCK = Lock()


def _lazy_manager() -> DeviceOrchestrator:
    """Create the shared device manager on first use with biometric consent checks enabled."""
    global _manager
    with _MANAGER_LOCK:
        if _manager is None:
            from fluctara.devices.orchestrator import DeviceOrchestrator

            _manager = DeviceOrchestrator(biometric_consent_checker=biometric_choice_given)
        return _manager


def physical_device_count(user_id: str) -> int:
    """Count the physical devices of an account that the socket has open.

    Parameters
    ----------
    user_id : str
        Account that connected them.

    Returns
    -------
    int
        Open connections without the synthetic sources.
    """
    return 0 if _manager is None else _manager.physical_count(user_id)


def disconnect_physical_devices(user_id: str) -> int:
    """Stop physical-device connections on the socket manager after purpose withdrawal.

    Parameters
    ----------
    user_id : str
        Authenticated account whose ``PUR-DEVICE`` grant was withdrawn.

    Returns
    -------
    int
        Number of physical device connections stopped on the WebSocket orchestrator.
    """
    if _manager is None:
        return 0
    return _manager.disconnect_physical(user_id)


def forget_ws_device_biometrics(user_id: str, db: Session) -> int:
    """Stop WebSocket physical streams and clear cached biometric frames for ``user_id``.

    Registered in :data:`fluctara.privacy.biometric_retention.BIOMETRIC_FORGETTERS`
    so withdrawing ``PUR-BIOMETRIC`` or erasing an account clears socket caches.
    """
    del db
    if _manager is None:
        return 0
    return _manager.forget_biometrics(user_id)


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


def _frame_refusal(
    user_id: str, frame: SignalFrame, sources: SensorSources | None
) -> dict[str, str] | None:
    """Refuse a frame without the biometric choice, beyond the plan, or for an ended loop."""
    # The loop loads the device stack, which importing this module leaves alone.
    from fluctara.api.v1.loop_plan import loop_refusal

    choice = biometric_choice_refusal_reason(user_id)
    if choice is not None:
        return biometric_choice_required_frame(choice)
    unplanned = None if sources is None else sources.refusal(frame.source)
    if unplanned is None:
        unplanned = loop_refusal(user_id)
    return None if unplanned is None else {**unplanned, "stream_id": frame.stream_id}


def _handle_sensor_bus_action(
    user_id: str,
    action: object,
    msg: dict[str, Any],
    sources: SensorSources | None = None,
) -> tuple[list[dict[str, Any]], bool] | None:
    """Return sensor replies without starting a device drain, or None for unrelated actions."""
    if action not in {
        "ingest_frame",
        "configure_sensor_bus",
        "unplug_sensor_stream",
        "sensor_bus_summary",
    }:
        return None

    from fluctara.closedloop.provider import get_coordinator
    from fluctara.contracts.frames import SignalFrame
    from fluctara.devices.sensor_projector import (
        ChannelProjectionConfig,
        SensorProjectorRefusalError,
        _parse_mode,
    )

    if action == "ingest_frame":
        raw_frame = msg.get("frame")
        if not isinstance(raw_frame, dict):
            return [{"type": "error", "msg": "ingest_frame.frame must be an object"}], False
        try:
            parsed = SignalFrame.model_validate(raw_frame)
        except ValidationError, ValueError, TypeError:
            return [{"type": "error", "msg": "invalid signal frame"}], False
        refusal = _frame_refusal(user_id, parsed, sources)
        if refusal is not None:
            return [refusal], False
        try:
            outcome = get_coordinator(user_id).ingest_sensor_frame(parsed)
        except SensorProjectorRefusalError as exc:
            return [{"type": "error", "msg": str(exc)}], False
        except RuntimeError as exc:
            logger.warning("sensor projection engine unavailable: %s", exc)
            return [
                {"type": "error", "msg": "Sensor projection engine is currently unavailable"}
            ], False
        return [
            {
                "type": "frame_ingested",
                "stream_id": parsed.stream_id,
                "admitted": outcome["admitted"],
                "admission": outcome["admission"],
                "reason": outcome["reason"],
                "projection": outcome["projection"],
                "adaptation": outcome["event"],
            }
        ], False

    if action == "configure_sensor_bus":
        stream_id = msg.get("stream_id")
        if not isinstance(stream_id, str) or not 1 <= len(stream_id) <= 128:
            return [{"type": "error", "msg": "stream_id must contain 1 to 128 characters"}], False
        ch_idx = msg.get("channel_index", 0)
        if isinstance(ch_idx, bool) or not isinstance(ch_idx, int) or not 0 <= ch_idx <= 65_535:
            return [{"type": "error", "msg": "channel_index must be an integer in 0..65535"}], False
        raw_mode = msg.get("mode", "auto")
        if not isinstance(raw_mode, str):
            return [{"type": "error", "msg": "mode must be a string"}], False
        try:
            mode = _parse_mode(raw_mode)
            raw_center = msg.get("center_hz")
            center_hz = (
                None
                if raw_center is None
                else _finite_number(raw_center, "center_hz", SensorProjectorRefusalError)
            )
            lat_s = _finite_number(
                msg.get("transport_latency_s", 0.0),
                "transport_latency_s",
                SensorProjectorRefusalError,
            )
            jit_s = _finite_number(
                msg.get("transport_jitter_s", 0.0),
                "transport_jitter_s",
                SensorProjectorRefusalError,
            )
            raw_obs = msg.get("kuramoto_obs_idx")
            obs_idx: int | None = None
            if raw_obs is not None:
                if isinstance(raw_obs, bool) or not isinstance(raw_obs, int):
                    raise SensorProjectorRefusalError(
                        "kuramoto_obs_idx must be an integer in 0..63"
                    )
                obs_idx = raw_obs
            cfg = ChannelProjectionConfig(
                mode=mode,
                center_hz=center_hz,
                transport_latency_s=lat_s,
                transport_jitter_s=jit_s,
                kuramoto_obs_idx=obs_idx,
            )
            get_coordinator(user_id).configure_sensor_channel(stream_id, ch_idx, cfg)
        except SensorProjectorRefusalError as exc:
            return [{"type": "error", "msg": str(exc)}], False
        except RuntimeError as exc:
            logger.warning("sensor projection engine unavailable: %s", exc)
            return [
                {"type": "error", "msg": "Sensor projection engine is currently unavailable"}
            ], False
        return [
            {
                "type": "sensor_bus_configured",
                "stream_id": stream_id,
                "channel_index": ch_idx,
            }
        ], False

    if action == "unplug_sensor_stream":
        stream_id = msg.get("stream_id")
        if not isinstance(stream_id, str) or not 1 <= len(stream_id) <= 128:
            return [{"type": "error", "msg": "stream_id must contain 1 to 128 characters"}], False
        try:
            detached = get_coordinator(user_id).unplug_sensor_stream(stream_id)
        except RuntimeError as exc:
            logger.warning("sensor projection engine unavailable: %s", exc)
            return [
                {"type": "error", "msg": "Sensor projection engine is currently unavailable"}
            ], False
        return [
            {
                "type": "sensor_stream_unplugged",
                "stream_id": stream_id,
                "detached_kuramoto_slots": [item[0] for item in detached],
            }
        ], False

    try:
        summary = get_coordinator(user_id).sensor_bus_summary()
    except RuntimeError as exc:
        logger.warning("sensor projection engine unavailable: %s", exc)
        return [
            {"type": "error", "msg": "Sensor projection engine is currently unavailable"}
        ], False
    return [{"type": "sensor_bus_summary", "data": summary}], False


def _physical_capability(
    dt: DeviceType, user_id: str, request: ConnectRequest, capability_service: object | None
) -> str | dict[str, Any]:
    """Return the discovered device identifier or a refusal frame before opening hardware."""
    from fluctara.devices.catalog import DEVICE_CATALOG
    from fluctara.devices.errors import DeviceNotIntegratedError

    info = DEVICE_CATALOG[dt]
    if not info.server_connectable:
        return {"type": "error", "msg": str(DeviceNotIntegratedError(info))}
    unplanned = SensorSources(user_id).refused_now()
    if unplanned is not None:
        return unplanned
    device_refusal = device_choice_refusal_reason(user_id)
    if device_refusal is not None:
        return device_choice_required_frame(device_refusal)
    from fluctara.devices.capability import (
        CapabilityDiscoveryService,
        CapabilityNotFoundError,
        CapabilityUnavailableError,
    )

    discovery_device_id = request.discovery_device_id
    if not discovery_device_id:
        return {
            "type": "error",
            "msg": "physical devices require a discovered capability descriptor",
        }
    if not isinstance(capability_service, CapabilityDiscoveryService):
        return {"type": "error", "msg": "capability service unavailable"}
    try:
        descriptor = capability_service.require_connectable(
            user_id,
            discovery_device_id,
            dt.value,
            allow_unqualified_device=request.allow_unqualified_device,
        )
    except (CapabilityNotFoundError, CapabilityUnavailableError) as exc:
        return {"type": "error", "msg": str(exc)}
    return descriptor.descriptor_id


def _connect_device(
    mgr: DeviceOrchestrator,
    user_id: str,
    msg: dict[str, Any],
    owned_device_ids: set[str],
    capability_service: object | None,
) -> tuple[list[dict[str, Any]], bool]:
    """Validate a connection and register ownership only after a successful start."""
    from fluctara.api.v1.devices import ConnectRequest, _synthetic_configs
    from fluctara.devices.catalog import DeviceType
    from fluctara.devices.errors import (
        DEVICE_CONNECT_UNAVAILABLE,
        BiometricChoiceRequiredError,
        DeviceNotIntegratedError,
        LocalHardwareRuntimeRequiredError,
    )
    from fluctara.devices.neuro.brainflow_adapter import DEVICE_CONNECT_ERRORS

    try:
        request = ConnectRequest.model_validate(msg)
    except ValidationError as exc:
        field = exc.errors(include_input=False)[0]["loc"][0]
        reason = (
            "Invalid BrainFlow ExG montage"
            if field == "brainflow_exg_montage"
            else f"Invalid connection field: {field}"
        )
        return [{"type": "error", "msg": reason}], False
    raw_type = request.device_type
    try:
        dt = DeviceType(raw_type)
    except ValueError:
        return [{"type": "error", "msg": f"Unknown device: {raw_type}"}], False
    synthetic = dt in {DeviceType.SYNTHETIC_EEG, DeviceType.SYNTHETIC_HR}
    capability_device_id = None
    if not synthetic:
        capability = _physical_capability(dt, user_id, request, capability_service)
        if isinstance(capability, dict):
            return [capability], False
        capability_device_id = capability
    eeg_cfg, hr_cfg = _synthetic_configs(request)
    try:
        result = mgr.connect(
            device_type=dt,
            serial_port=request.serial_port,
            mac_address=request.mac_address,
            eeg_config=eeg_cfg,
            hr_config=hr_cfg,
            owner=user_id,
            capability_device_id=capability_device_id,
            brainflow_exg_montage=request.brainflow_exg_montage,
        )
    except BiometricChoiceRequiredError:
        reason = biometric_choice_refusal_reason(user_id) or "missing_grant"
        return [biometric_choice_required_frame(reason)], False
    except (DeviceNotIntegratedError, LocalHardwareRuntimeRequiredError, ValueError) as exc:
        return [{"type": "error", "msg": str(exc)}], False
    except DEVICE_CONNECT_ERRORS as exc:
        # A missing driver or an unusable board names server setup; log it instead.
        logger.warning("device connect unavailable: %s", exc)
        return [{"type": "error", "msg": DEVICE_CONNECT_UNAVAILABLE}], False
    owned_device_ids.add(result["device_id"])
    return [{"type": "connected", **result}], True


def _handle_action(
    mgr: DeviceOrchestrator,
    user_id: str,
    msg: dict[str, Any],
    owned_device_ids: set[str],
    capability_service: object | None = None,
    sources: SensorSources | None = None,
) -> tuple[list[dict[str, Any]], bool]:
    """Dispatch one client message to the (owner-scoped) manager.

    Pure and synchronous — the async endpoint only performs the socket I/O — so
    every connect / disconnect / status branch is exercised without the
    WebSocket portal thread. Returns the messages to send back and whether the
    caller should ensure the sample-drain task is running (a connect started a
    device). All manager calls carry ``user_id`` as ``owner`` so one account can
    neither operate on nor stream another's device. ``sources`` holds the browser
    sensors that the plan of the account has admitted on this socket.
    """
    action = msg.get("action")
    if not isinstance(action, str):
        return [{"type": "error", "msg": "action must be a string"}], False

    if action == "connect":
        return _connect_device(mgr, user_id, msg, owned_device_ids, capability_service)

    if action == "disconnect":
        device_id = msg.get("device_id")
        if not isinstance(device_id, str) or not device_id:
            return [{"type": "error", "msg": "device_id must be a non-empty string"}], False
        try:
            mgr.disconnect(device_id, owner=user_id)
        except KeyError:
            return [{"type": "error", "msg": f"Not found: {device_id}"}], False
        owned_device_ids.discard(device_id)
        return [{"type": "disconnected", "device_id": device_id}], False

    if action == "status":
        return [{"type": "status", **mgr.status(owner=user_id)}], False

    sensor_handled = _handle_sensor_bus_action(user_id, action, msg, sources)
    if sensor_handled is not None:
        return sensor_handled

    return [{"type": "error", "msg": f"Unknown action: {action}"}], False


def _answer_command(
    mgr: DeviceOrchestrator,
    user_id: str,
    msg: dict[str, Any],
    owned_device_ids: set[str],
    sources: SensorSources,
) -> tuple[list[dict[str, Any]], bool]:
    """Dispatch one message with a database session of its own; runs outside the event loop."""
    from fluctara.db.engine import get_session
    from fluctara.devices.capability import CapabilityDiscoveryService

    with get_session() as db:
        return _handle_action(
            mgr, user_id, msg, owned_device_ids, CapabilityDiscoveryService(db), sources
        )


async def _receive_command(ws: WebSocket) -> dict[str, Any] | None:
    """Decode one text command and report framing errors without ending the stream."""
    event = await ws.receive()
    if event["type"] == "websocket.disconnect":
        raise WebSocketDisconnect(event["code"])
    text = event.get("text")
    if text is not None:
        try:
            command = json.loads(text)
        except ValueError, RecursionError:
            pass
        else:
            if isinstance(command, dict):
                return command
            await ws.send_json({"type": "error", "msg": "message must be an object"})
            return None
    await ws.send_json({"type": "error", "msg": "expected a JSON text message"})
    return None


def _release_devices(mgr: DeviceOrchestrator, device_ids: set[str]) -> None:
    """Disconnect the devices of an ended socket that a withdrawal has not disconnected yet."""
    # The stack calls every step even when one of them fails, and raises the failure after.
    with contextlib.ExitStack() as steps:
        for device_id in device_ids:
            steps.enter_context(contextlib.suppress(KeyError))
            steps.callback(mgr.disconnect, device_id)


@router.websocket("/ws/devices")
async def devices_stream(ws: WebSocket, user_id: SensorAccount = None) -> None:
    """Serve owner-scoped device actions and forward the owner's samples.

    Physical device ``connect`` actions require the explicit ``PUR-DEVICE``
    choice (otherwise answering :func:`~fluctara.ws.auth.device_choice_required_frame`
    with the gate's coded denial reason, matching REST
    ``POST /api/v1/devices/connect``), and withdrawing ``PUR-DEVICE`` stops
    physical connections on this socket manager via
    :func:`disconnect_physical_devices`. Every ``ingest_frame`` payload targets
    the account's own closed-loop coordinator and therefore requires
    ``PUR-BIOMETRIC`` regardless of client-supplied ``frame.source.simulated``
    (otherwise answering :func:`~fluctara.ws.auth.biometric_choice_required_frame`
    with the gate's coded denial reason without touching the
    coordinator, matching ``/ws/closedloop``). Server-generated synthetic
    devices (``synthetic_eeg``, ``synthetic_hr``) need no ``PUR-DEVICE`` choice.
    """
    if user_id is None:
        return
    mgr = await asyncio.to_thread(_lazy_manager)
    queue = SampleQueue(maxsize=100)
    mgr.add_listener(queue, owner=user_id)
    owned_device_ids: set[str] = set()
    sources = SocketSensors(user_id)

    async def _drain_queue() -> None:
        """Recheck ownership because a device can disconnect while its samples wait."""
        while True:
            try:
                data = await queue.next()
                if mgr.owner_of(data.get("device_id", "")) == user_id:
                    await ws.send_json({"type": "eeg_data", **data})
            except Exception:
                await asyncio.sleep(0.05)

    drain_task: asyncio.Task[None] | None = None

    try:
        while True:
            msg = await _receive_command(ws)
            if msg is None:
                continue
            in_thread = run_waiting if sources.may_wait(msg) else asyncio.to_thread
            responses, start_drain = await in_thread(
                _answer_command, mgr, user_id, msg, owned_device_ids, sources
            )
            for response in responses:
                await ws.send_json(response)
            if start_drain and (drain_task is None or drain_task.done()):
                drain_task = asyncio.create_task(_drain_queue())
    except WebSocketDisconnect:
        pass
    finally:
        if drain_task is not None:
            drain_task.cancel()
        mgr.remove_listener(queue)
        if owned_device_ids:
            await asyncio.shield(run_waiting(_release_devices, mgr, owned_device_ids))
