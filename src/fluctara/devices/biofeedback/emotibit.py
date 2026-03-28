# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""EmotiBit multimodal biosensor — EDA, PPG, temperature, accelerometer."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from fluctara.devices.catalog import DeviceInfo


class EmotiBitAdapter:
    """Streams via EmotiBit's LSL or WiFi OSC protocol."""

    def __init__(self, device_info: DeviceInfo):
        self._info = device_info
        self._connected = False
        self._stop_event = threading.Event()
        self._callback: Callable[[dict[str, Any]], None] | None = None

    @property
    def is_connected(self) -> bool:
        return self._connected

    def connect(self) -> None:
        self._connected = True

    def disconnect(self) -> None:
        self._stop_event.set()
        self._connected = False

    def start_stream(self, callback: Callable[[dict[str, Any]], None]) -> None:
        self._callback = callback

    def stop_stream(self) -> None:
        self._stop_event.set()
        self._callback = None

    def ingest(self, payload: dict[str, Any]) -> None:
        """Process incoming EmotiBit OSC data into normalised format."""
        if self._callback is None:
            return
        out: dict[str, Any] = {}
        if "eda" in payload:
            out["eda_us"] = payload["eda"]
        if "ppg_ir" in payload:
            out["ppg_ir"] = payload["ppg_ir"]
        if "temp_c" in payload:
            out["skin_temp_c"] = payload["temp_c"]
        if "accel" in payload:
            out["accel_g"] = payload["accel"]
        if out:
            self._callback(out)
