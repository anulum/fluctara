# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Ble Transport
"""BLE transport layer using bleak."""

from __future__ import annotations

from typing import Any

try:
    from bleak import BleakClient, BleakScanner  # noqa: F401 — availability probe

    HAS_BLEAK = True
except ImportError:
    HAS_BLEAK = False


def _require_bleak() -> None:
    if not HAS_BLEAK:
        raise RuntimeError("BLE transport requires bleak: pip install bleak")


class BLETransport:
    def __init__(self, name_filter: str | None = None, service_uuid: str | None = None):
        _require_bleak()
        self._name_filter = name_filter
        self._service_uuid = service_uuid
        self._client: BleakClient | None = None

    async def scan(self, timeout_s: float = 5.0) -> list[dict[str, Any]]:
        devices = await BleakScanner.discover(timeout=timeout_s)
        results = []
        for d in devices:
            if self._name_filter and (d.name is None or self._name_filter not in d.name):
                continue
            rssi = getattr(d, "rssi", None)
            results.append({"name": d.name or "", "address": d.address, "rssi": rssi})
        return results

    async def connect(self, address: str) -> Any:
        client = BleakClient(address)
        await client.connect()
        self._client = client
        return client

    async def disconnect(self) -> None:
        if self._client is not None and self._client.is_connected:
            await self._client.disconnect()
        self._client = None

    @property
    def is_connected(self) -> bool:
        return self._client is not None and self._client.is_connected
