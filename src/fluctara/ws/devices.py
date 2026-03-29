# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""WebSocket endpoint for device control and real-time EEG/HR streaming."""

from __future__ import annotations

import asyncio
from queue import Queue
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from fluctara.ws.auth import authenticate_ws

if TYPE_CHECKING:
    from fluctara.devices.manager import DeviceManager

router = APIRouter()

_manager: DeviceManager | None = None


def _lazy_manager() -> DeviceManager:
    global _manager
    if _manager is None:
        from fluctara.devices.manager import DeviceManager

        _manager = DeviceManager()
    return _manager


@router.websocket("/ws/devices")
async def devices_stream(ws: WebSocket) -> None:
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return
    mgr = _lazy_manager()
    queue: Queue[dict[str, Any]] = Queue(maxsize=100)
    mgr.add_listener(queue)
    loop = asyncio.get_running_loop()

    async def _drain_queue() -> None:
        while True:
            try:
                data = await asyncio.wait_for(
                    loop.run_in_executor(None, queue.get, True, 0.5),
                    timeout=1.0,
                )
                await ws.send_json({"type": "eeg_data", **data})
            except Exception:
                await asyncio.sleep(0.05)

    drain_task: asyncio.Task[None] | None = None

    try:
        while True:
            msg = await ws.receive_json()
            action = msg.get("action")

            if action == "connect":
                from fluctara.devices.catalog import DeviceType
                from fluctara.devices.neuro.synthetic import SyntheticEEGConfig, SyntheticHRConfig

                raw_type = msg.get("device_type", "")
                try:
                    dt = DeviceType(raw_type)
                except ValueError:
                    await ws.send_json({"type": "error", "msg": f"Unknown device: {raw_type}"})
                    continue
                eeg_cfg = None
                if msg.get("eeg_frequency_hz") is not None:
                    eeg_cfg = SyntheticEEGConfig(frequency_hz=msg["eeg_frequency_hz"])
                hr_cfg = None
                if msg.get("hr_bpm") is not None:
                    hr_cfg = SyntheticHRConfig(bpm=msg["hr_bpm"])
                try:
                    result = mgr.connect(
                        device_type=dt,
                        serial_port=msg.get("serial_port"),
                        mac_address=msg.get("mac_address"),
                        eeg_config=eeg_cfg,
                        hr_config=hr_cfg,
                    )
                    await ws.send_json({"type": "connected", **result})
                    if drain_task is None or drain_task.done():
                        drain_task = asyncio.create_task(_drain_queue())
                except (RuntimeError, ValueError) as exc:
                    await ws.send_json({"type": "error", "msg": str(exc)})

            elif action == "disconnect":
                device_id = msg.get("device_id", "")
                try:
                    mgr.disconnect(device_id)
                    await ws.send_json({"type": "disconnected", "device_id": device_id})
                except KeyError:
                    await ws.send_json({"type": "error", "msg": f"Not found: {device_id}"})

            elif action == "status":
                await ws.send_json({"type": "status", **mgr.status()})

            else:
                await ws.send_json({"type": "error", "msg": f"Unknown action: {action}"})

    except WebSocketDisconnect:
        pass
    finally:
        if drain_task is not None:
            drain_task.cancel()
        mgr.remove_listener(queue)
