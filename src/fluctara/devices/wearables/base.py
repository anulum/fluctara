# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Base class for wearable device adapters."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from fluctara.devices.catalog import DeviceInfo


class WearableAdapter:
    HR_SERVICE = "0000180d-0000-1000-8000-00805f9b34fb"
    HR_CHAR = "00002a37-0000-1000-8000-00805f9b34fb"

    def __init__(self, device_info: DeviceInfo):
        self._info = device_info
        self._connected = False
        self._stop_event = threading.Event()
        self._callback: Callable[[dict[str, Any]], None] | None = None

    @property
    def is_connected(self) -> bool:
        return self._connected

    @property
    def device_info(self) -> DeviceInfo:
        return self._info

    def start_stream(self, callback: Callable[[dict[str, Any]], None]) -> None:
        self._callback = callback

    def stop_stream(self) -> None:
        self._stop_event.set()
        self._callback = None

    @staticmethod
    def parse_hr_notification(data: bytes) -> dict[str, Any]:
        """Parse standard BLE Heart Rate Measurement characteristic (0x2A37)."""
        flags = data[0]
        hr_16bit = flags & 0x01
        rr_present = (flags >> 4) & 0x01

        offset = 1
        if hr_16bit:
            hr = int.from_bytes(data[offset : offset + 2], "little")
            offset += 2
        else:
            hr = data[offset]
            offset += 1

        rr_intervals = []
        if rr_present:
            while offset + 1 < len(data):
                rr_raw = int.from_bytes(data[offset : offset + 2], "little")
                rr_intervals.append(rr_raw * 1000.0 / 1024.0)
                offset += 2

        return {"hr_bpm": hr, "rr_intervals_ms": rr_intervals}
