# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Base
"""Base class for wearable device adapters.

A Bluetooth heart-rate notification carries as many R-R intervals as fit in the packet, and each
one is a separate beat-to-beat measurement. :meth:`WearableAdapter.deliver_hr_notification`
delivers one payload per interval so none is dropped; HRV is computed from the intervals, so
keeping only the last of a packet silently shortens the series every measure rests on.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

from fluctara.devices.catalog import DeviceInfo


class WearableAdapter:
    """Base of the Bluetooth heart-rate adapters: stream state and 0x2A37 notification parsing."""

    HR_SERVICE = "0000180d-0000-1000-8000-00805f9b34fb"
    HR_CHAR = "00002a37-0000-1000-8000-00805f9b34fb"

    def __init__(self, device_info: DeviceInfo):
        """Prepare an unconnected adapter for ``device_info`` with no stream callback."""
        self._info = device_info
        self._connected = False
        self._stop_event = threading.Event()
        self._callback: Callable[[dict[str, Any]], None] | None = None

    @property
    def is_connected(self) -> bool:
        """Whether the adapter is connected to its device."""
        return self._connected

    @property
    def device_info(self) -> DeviceInfo:
        """The catalogue entry of the device."""
        return self._info

    def start_stream(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """Deliver every parsed reading to ``callback`` from now on."""
        self._callback = callback

    def stop_stream(self) -> None:
        """Signal the stream to stop and drop the callback."""
        self._stop_event.set()
        self._callback = None

    def deliver_hr_notification(self, data: bytes, **extra: Any) -> None:
        """Deliver one payload per R-R interval in the packet, or one without any.

        Parameters
        ----------
        data : bytes
            The raw Heart Rate Measurement characteristic value.
        **extra : Any
            Fields to add to every payload, such as a device's own coherence reading.
        """
        if self._callback is None:
            return
        parsed = self.parse_hr_notification(data)
        base: dict[str, Any] = {"hr_bpm": parsed["hr_bpm"], **extra}
        intervals = parsed["rr_intervals_ms"]
        if not intervals:
            self._callback(dict(base))
            return
        for interval in intervals:
            self._callback({**base, "hr_rr_ms": interval})

    @staticmethod
    def parse_hr_notification(data: bytes) -> dict[str, Any]:
        """Parse standard BLE Heart Rate Measurement characteristic (0x2A37).

        The flags say whether the heart rate is 8 or 16 bits, whether a 2-byte Energy Expended
        field follows it (bit 3, skipped: it is not a beat interval) and whether R-R intervals
        in 1/1024 s close the packet (bit 4); the intervals are returned in milliseconds.
        """
        flags = data[0]
        hr_16bit = flags & 0x01
        energy_present = (flags >> 3) & 0x01
        rr_present = (flags >> 4) & 0x01

        offset = 1
        if hr_16bit:
            hr = int.from_bytes(data[offset : offset + 2], "little")
            offset += 2
        else:
            hr = data[offset]
            offset += 1
        if energy_present:
            offset += 2

        rr_intervals = []
        if rr_present:
            while offset + 1 < len(data):
                rr_raw = int.from_bytes(data[offset : offset + 2], "little")
                rr_intervals.append(rr_raw * 1000.0 / 1024.0)
                offset += 2

        return {"hr_bpm": hr, "rr_intervals_ms": rr_intervals}
