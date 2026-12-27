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
delivers every interval in order while the subscription is active. Keeping only the last
interval would silently shorten the series used to compute heart rate variability.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from fluctara.devices.catalog import DeviceInfo


@dataclass(frozen=True, slots=True, eq=False)
class _Subscription:
    """Identify one registration even if the same receiver subscribes twice."""

    callback: Callable[[dict[str, Any]], None]


class WearableAdapter:
    """Base of the Bluetooth heart-rate adapters: stream state and 0x2A37 notification parsing."""

    HR_SERVICE = "0000180d-0000-1000-8000-00805f9b34fb"
    HR_CHAR = "00002a37-0000-1000-8000-00805f9b34fb"

    def __init__(self, device_info: DeviceInfo) -> None:
        """Prepare an unconnected adapter for ``device_info`` with no stream callback."""
        self._info = device_info
        self._connected = False
        self._subscription: _Subscription | None = None

    @property
    def is_connected(self) -> bool:
        """Whether the adapter is connected to its device."""
        return self._connected

    @property
    def device_info(self) -> DeviceInfo:
        """The catalogue entry of the device."""
        return self._info

    def start_stream(self, callback: Callable[[dict[str, Any]], None]) -> None:
        """Begin a new subscription with the next packet, even for a returning receiver."""
        self._subscription = _Subscription(callback)

    def stop_stream(self) -> None:
        """Discard pending readings without waiting for a callback already in progress."""
        self._subscription = None

    def _deliver(self, subscription: _Subscription, reading: dict[str, Any]) -> bool:
        """Send a reading only to the subscription that was active at packet entry."""
        if self._subscription is not subscription:
            return False
        subscription.callback(reading)
        return True

    def on_notification(self, _sender: object, data: bytes) -> None:
        """Receive a Bluetooth Heart Rate Measurement from the characteristic callback."""
        self.deliver_hr_notification(data)

    # Retain the callback name used by existing Bluetooth registrations.
    _on_notification = on_notification

    def deliver_hr_notification(self, data: bytes, **extra: Any) -> None:
        """Deliver one reading per R-R interval, or just the heart rate if there are none.

        Stopping or replacing the subscription discards any remaining intervals in
        this packet. A receiver may do either from inside its callback.

        Parameters
        ----------
        data : bytes
            The raw Heart Rate Measurement characteristic value.
        **extra : Any
            Fields to add to every payload, such as a device's own coherence reading.
        """
        subscription = self._subscription
        if subscription is None:
            return
        parsed = self.parse_hr_notification(data)
        base: dict[str, Any] = {"hr_bpm": parsed["hr_bpm"], **extra}
        intervals = parsed["rr_intervals_ms"]
        if not intervals:
            self._deliver(subscription, base)
            return
        for interval in intervals:
            if not self._deliver(subscription, {**base, "hr_rr_ms": interval}):
                break

    @staticmethod
    def parse_hr_notification(data: bytes) -> dict[str, Any]:
        """Parse standard BLE Heart Rate Measurement characteristic (0x2A37).

        The flags say whether the heart rate is 8 or 16 bits, whether a 2-byte Energy Expended
        field follows it (bit 3, skipped: it is not a beat interval) and whether R-R intervals
        in 1/1024 s close the packet (bit 4); the intervals are returned in milliseconds.

        Parameters
        ----------
        data : bytes
            The raw characteristic value.

        Returns
        -------
        dict[str, Any]
            ``hr_bpm``, the heart rate in beats per minute, and ``rr_intervals_ms``, the R-R
            intervals in milliseconds, empty when the packet carries none.

        Raises
        ------
        ValueError
            If a required field or a declared interval is missing or truncated.
        """
        if not data:
            raise ValueError("Missing BLE heart rate flags")
        flags = data[0]
        hr_end = 3 if flags & 0x01 else 2
        if len(data) < hr_end:
            raise ValueError("Incomplete BLE heart rate value")
        offset = hr_end + (2 if flags & 0x08 else 0)
        if len(data) < offset:
            raise ValueError("Incomplete BLE energy expended field")
        hr = int.from_bytes(data[1:hr_end], "little")
        rr_intervals = []
        if flags & 0x10:
            # HRS 1.0 §3.1.1.4 requires one or more complete intervals.
            remaining = len(data) - offset
            if remaining < 2 or remaining % 2:
                raise ValueError("Missing or incomplete BLE RR interval")
            for start in range(offset, len(data), 2):
                rr_raw = int.from_bytes(data[start : start + 2], "little")
                rr_intervals.append(rr_raw * 1000.0 / 1024.0)

        return {"hr_bpm": hr, "rr_intervals_ms": rr_intervals}
