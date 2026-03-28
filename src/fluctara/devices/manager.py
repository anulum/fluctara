# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Central device orchestrator — routes data to EVS + biometrics pipelines."""

from __future__ import annotations

import contextlib
import threading
import time
import uuid
from dataclasses import dataclass, field
from queue import Full, Queue
from typing import Any

from fluctara.devices.catalog import (
    DEVICE_CATALOG,
    DeviceInfo,
    DeviceType,
)
from fluctara.devices.neuro.brainflow_adapter import BrainFlowAdapter
from fluctara.devices.neuro.synthetic import (
    SyntheticDevice,
    SyntheticEEGConfig,
    SyntheticHRConfig,
)


@dataclass
class DeviceConnection:
    device_info: DeviceInfo
    adapter: BrainFlowAdapter | None = None
    synthetic: SyntheticDevice | None = None
    device_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    connected_at: float = field(default_factory=time.time)
    samples_received: int = 0
    last_sample_time: float | None = None


class DeviceManager:
    def __init__(self) -> None:
        self._connections: dict[str, DeviceConnection] = {}
        self._lock = threading.Lock()
        self._listeners: list[Queue[Any]] = []
        self._evs_engine: Any = None
        self._biometrics_engine: Any = None
        self._coordinator: Any = None
        self._latest_data: dict[str, Any] | None = None

    def set_evs_engine(self, engine: Any) -> None:
        self._evs_engine = engine

    def set_biometrics_engine(self, engine: Any) -> None:
        self._biometrics_engine = engine

    def set_coordinator(self, coordinator: Any) -> None:
        self._coordinator = coordinator

    def add_listener(self, queue: Queue[Any]) -> None:
        with self._lock:
            self._listeners.append(queue)

    def remove_listener(self, queue: Queue[Any]) -> None:
        with self._lock, contextlib.suppress(ValueError):
            self._listeners.remove(queue)

    def list_catalog(self) -> list[dict[str, Any]]:
        return [
            {
                "device_type": info.device_type.value,
                "category": info.category.value,
                "board_id": info.board_id,
                "eeg_channels": list(info.eeg_channels),
                "sample_rate": info.sample_rate,
                "display_name": info.display_name,
            }
            for info in DEVICE_CATALOG.values()
        ]

    def connect(
        self,
        device_type: DeviceType,
        serial_port: str | None = None,
        mac_address: str | None = None,
        eeg_config: SyntheticEEGConfig | None = None,
        hr_config: SyntheticHRConfig | None = None,
    ) -> dict[str, Any]:
        info = DEVICE_CATALOG.get(device_type)
        if info is None:
            raise ValueError(f"Unknown device type: {device_type}")

        conn = DeviceConnection(device_info=info)

        if device_type in (DeviceType.SYNTHETIC_EEG, DeviceType.SYNTHETIC_HR):
            if device_type == DeviceType.SYNTHETIC_EEG:
                eeg_config = eeg_config or SyntheticEEGConfig()
            elif device_type == DeviceType.SYNTHETIC_HR:
                hr_config = hr_config or SyntheticHRConfig()
                eeg_config = None
            conn.synthetic = SyntheticDevice(eeg_config=eeg_config, hr_config=hr_config)
            cb_did: str = conn.device_id
            conn.synthetic.start(lambda data, did=cb_did: self._on_device_data(did, data))  # type: ignore[misc]
        else:
            adapter = BrainFlowAdapter(info)
            adapter.connect(serial_port=serial_port, mac_address=mac_address)
            conn.adapter = adapter
            stream_did: str = conn.device_id
            adapter.start_stream(lambda data, did=stream_did: self._on_device_data(did, data))  # type: ignore[misc]

        with self._lock:
            self._connections[conn.device_id] = conn

        return {
            "device_id": conn.device_id,
            "device_type": device_type.value,
            "status": "connected",
        }

    def disconnect(self, device_id: str) -> None:
        with self._lock:
            conn = self._connections.pop(device_id, None)
        if conn is None:
            raise KeyError(f"No device with id: {device_id}")
        if conn.synthetic is not None:
            conn.synthetic.stop()
        if conn.adapter is not None:
            conn.adapter.disconnect()

    def status(self) -> dict[str, Any]:
        with self._lock:
            connections = {}
            for did, conn in self._connections.items():
                connections[did] = {
                    "device_type": conn.device_info.device_type.value,
                    "category": conn.device_info.category.value,
                    "display_name": conn.device_info.display_name,
                    "samples_received": conn.samples_received,
                    "last_sample_time": conn.last_sample_time,
                    "connected_at": conn.connected_at,
                }
        return {"connections": connections}

    def latest_data(self) -> dict[str, Any] | None:
        return self._latest_data

    def _on_device_data(self, device_id: str, data: dict[str, Any]) -> None:
        with self._lock:
            conn = self._connections.get(device_id)
            if conn is None:
                return
            eeg = data.get("eeg_channels")
            n = len(eeg[0]) if eeg else 0
            conn.samples_received += n
            conn.last_sample_time = time.time()

        data["device_id"] = device_id
        self._latest_data = data

        if eeg and self._evs_engine is not None:
            for voltage in eeg[0]:
                self._evs_engine.add_sample(voltage)

        if eeg and self._biometrics_engine is not None:
            for ch_data in eeg:
                if len(ch_data) >= 256:
                    self._biometrics_engine.eeg_band_powers(ch_data[:256])

        hr_rr = data.get("hr_rr_ms")
        if hr_rr is not None and self._biometrics_engine is not None:
            self._biometrics_engine.add_rr_interval(hr_rr)

        if self._coordinator is not None:
            self._coordinator.on_data(data)

        with self._lock:
            listeners = list(self._listeners)
        for q in listeners:
            try:
                q.put_nowait(data)
            except Full:
                try:
                    q.get_nowait()
                    q.put_nowait(data)
                except Exception:
                    pass
