# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Ble Transport
"""BLE transport layer using bleak."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from bleak import BleakClient, BleakScanner
else:
    try:
        from bleak import BleakClient, BleakScanner
    except ImportError:
        BleakClient = None
        BleakScanner = None

HAS_BLEAK = BleakClient is not None


def _require_bleak() -> None:
    """Require the Bleak dependency before using the Bluetooth transport."""
    if not HAS_BLEAK:
        raise RuntimeError("BLE transport requires bleak: pip install bleak")


class BLETransport:
    """Scan for and connect to Bluetooth LE devices through ``bleak``."""

    def __init__(self, name_filter: str | None = None, service_uuid: str | None = None):
        """Keep the scan's name filter; ``service_uuid`` is stored but not read.

        Raises ``RuntimeError`` when ``bleak`` is not installed.
        """
        _require_bleak()
        self._name_filter = name_filter
        self._service_uuid = service_uuid
        self._client: BleakClient | None = None

    async def scan(self, timeout_s: float = 5.0) -> list[dict[str, Any]]:
        """Discover devices for ``timeout_s`` seconds; name, address and RSSI of those matching."""
        devices = await BleakScanner.discover(timeout=timeout_s)
        results = []
        for d in devices:
            if self._name_filter and (d.name is None or self._name_filter not in d.name):
                continue
            rssi = getattr(d, "rssi", None)
            results.append({"name": d.name or "", "address": d.address, "rssi": rssi})
        return results

    async def connect(self, address: str) -> Any:
        """Connect to the device at ``address`` and return the connected client."""
        client = BleakClient(address)
        try:
            await client.connect()
        except BaseException:
            # The link can already be open while Bleak discovers GATT services.
            await client.disconnect()
            raise
        self._client = client
        return client

    async def disconnect(self) -> None:
        """Disconnect the client if it is connected, then forget it."""
        if self._client is not None and self._client.is_connected:
            await self._client.disconnect()
        self._client = None

    @property
    def is_connected(self) -> bool:
        """Whether a client is held and connected."""
        return self._client is not None and self._client.is_connected
