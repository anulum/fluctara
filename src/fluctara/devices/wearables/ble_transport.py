# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bluetooth LE transport
"""Discover Bluetooth LE services and own a single Bleak connection."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any
from uuid import UUID

if TYPE_CHECKING:
    from bleak import BleakClient, BleakScanner
    from bleak.backends.client import BaseBleakClient
    from bleak.backends.device import BLEDevice
    from bleak.backends.scanner import AdvertisementData, BaseBleakScanner
else:
    try:
        from bleak import BleakClient, BleakScanner
    except ImportError:
        BleakClient = None
        BleakScanner = None

HAS_BLEAK = BleakClient is not None


def bluetooth_uuid(value: int | str) -> str:
    """Expand a Bluetooth assigned number or UUID to a canonical 128-bit string.

    Numeric identifiers from service profiles have at most 32 bits.
    Short text forms contain four or eight hexadecimal digits.
    Invalid identifiers raise ``ValueError``.
    """
    if isinstance(value, int):
        if isinstance(value, bool) or not 0 <= value <= 0xFFFFFFFF:
            raise ValueError("Bluetooth assigned numbers must be unsigned 32-bit integers")
        value = f"{value:08x}"
    if len(value) in (4, 8):
        if not re.fullmatch(r"[0-9a-fA-F]+", value):
            raise ValueError("Invalid short Bluetooth UUID")
        value = f"{value:0>8}-0000-1000-8000-00805f9b34fb"
    return str(UUID(value))


class BLETransport:
    """Scan for and connect to Bluetooth LE devices through Bleak."""

    def __init__(
        self,
        name_filter: str | None = None,
        service_uuid: int | str | None = None,
        *,
        scanner_backend: type[BaseBleakScanner] | None = None,
        client_backend: type[BaseBleakClient] | None = None,
    ) -> None:
        """Select a name substring, an advertised service and optional Bleak backends.

        Missing Bleak raises ``RuntimeError``. An invalid service UUID raises ``ValueError``.
        """
        if not HAS_BLEAK:
            raise RuntimeError("BLE transport requires bleak: pip install bleak")
        self._name_filter = name_filter or ""
        self._service_uuid = bluetooth_uuid(service_uuid) if service_uuid is not None else None
        self._scanner_options: BleakScanner.ExtraArgs = {}
        if scanner_backend is not None:
            self._scanner_options["backend"] = scanner_backend
        if self._service_uuid is not None:
            self._scanner_options["service_uuids"] = [self._service_uuid]
        self._client_backend = client_backend
        self._client: BleakClient | None = None
        self._connection_lock = asyncio.Lock()

    def matching_devices(
        self, advertisements: Mapping[str, tuple[BLEDevice, AdvertisementData]]
    ) -> list[dict[str, Any]]:
        """Select devices from a Bleak scan or a running scanner's advertisement snapshot."""
        results = []
        for device, data in advertisements.values():
            name = device.name or data.local_name or ""
            if self._name_filter not in name:
                continue
            # Some backends pass through advertisements even with a service filter.
            if self._service_uuid is not None and self._service_uuid not in map(
                str.lower, data.service_uuids
            ):
                continue
            results.append({"name": name, "address": device.address, "rssi": data.rssi})
        return results

    async def scan(self, timeout_s: float = 5.0) -> list[dict[str, Any]]:
        """Discover matching devices and their most recently advertised signal strengths."""
        advertisements = await BleakScanner.discover(
            timeout=timeout_s, return_adv=True, **self._scanner_options
        )
        return self.matching_devices(advertisements)

    async def connect(self, address: str) -> BleakClient:
        """Connect to the device at ``address`` and return the connected client.

        A second connection raises ``RuntimeError`` while the first client is still connected.
        """
        async with self._connection_lock:
            if self.is_connected:
                raise RuntimeError("Disconnect the current BLE client before connecting again")
            client = BleakClient(address, backend=self._client_backend)
            try:
                await client.connect()
            except BaseException:
                # The link can already be open while Bleak discovers GATT services.
                await client.disconnect()
                raise
            self._client = client
            return client

    async def disconnect(self) -> None:
        """Disconnect the current client and forget any inactive connection."""
        async with self._connection_lock:
            if self._client is not None and self._client.is_connected:
                await self._client.disconnect()
            self._client = None

    @property
    def is_connected(self) -> bool:
        """Whether a client is held and connected."""
        return self._client is not None and self._client.is_connected
