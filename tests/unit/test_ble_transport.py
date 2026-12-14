# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Ble Transport
"""Unit tests for the bleak-backed Bluetooth LE transport layer."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from fluctara.devices.wearables import ble_transport
from fluctara.devices.wearables.ble_transport import HAS_BLEAK
from tests.unit._module_copy import fresh_copy


@dataclass(frozen=True)
class _StubBleDevice:
    """Deterministic Bluetooth LE advertisement record returned by a stub scanner."""

    name: str | None
    address: str
    rssi: int = -50


class _StubBleakScanner:
    """Typed scanner double recording discovery timeout calls deterministically."""

    def __init__(self, devices: Sequence[object]) -> None:
        """Store the fixed discovery sequence to emit on each ``discover`` call."""
        self._devices = list(devices)
        self.calls: list[float] = []

    async def discover(self, *, timeout: float = 5.0) -> list[object]:
        """Record ``timeout`` and return the configured discovery records."""
        self.calls.append(timeout)
        return list(self._devices)


class _StubBleakClient:
    """Typed client double tracking connect and disconnect calls."""

    def __init__(self, address: str, *, connected_after_connect: bool = True) -> None:
        """Initialise an unconnected stub client targeting ``address``."""
        self.address = address
        self._connected_after_connect = connected_after_connect
        self.is_connected = False
        self.connect_calls = 0
        self.disconnect_calls = 0

    async def connect(self) -> None:
        """Record a connection attempt and apply the configured connected state."""
        self.connect_calls += 1
        self.is_connected = self._connected_after_connect

    async def disconnect(self) -> None:
        """Record a disconnection call and clear the connected state."""
        self.disconnect_calls += 1
        self.is_connected = False


@contextmanager
def _swap_attrs(target: object, **overrides: object) -> Iterator[None]:
    """Temporarily replace existing module or class attributes and restore them on exit."""
    saved = {name: getattr(target, name) for name in overrides}
    for name, value in overrides.items():
        setattr(target, name, value)
    try:
        yield
    finally:
        for name, value in saved.items():
            setattr(target, name, value)


def test_has_bleak_flag() -> None:
    """Module exposes a boolean availability flag for bleak."""
    assert isinstance(HAS_BLEAK, bool)


def test_import_transport_class() -> None:
    """The public transport can be constructed and initially exposes no connection."""
    from fluctara.devices.wearables.ble_transport import BLETransport

    transport = BLETransport()
    assert transport.is_connected is False


# ===================================================================
# 3. BLE Transport
# ===================================================================


class TestBLETransport:
    """Behavioural tests for scanning, connecting, and disconnecting BLETransport."""

    def test_init_raises_without_bleak(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Importing without bleak sets HAS_BLEAK False and refuses BLETransport construction."""
        copy = fresh_copy(ble_transport, monkeypatch, modules={"bleak": None})
        assert copy.HAS_BLEAK is False
        with pytest.raises(RuntimeError, match="BLE transport requires bleak: pip install bleak"):
            copy._require_bleak()
        with pytest.raises(RuntimeError, match="BLE transport requires bleak: pip install bleak"):
            copy.BLETransport()
        with pytest.raises(RuntimeError, match="BLE transport requires bleak: pip install bleak"):
            copy.BLETransport(name_filter="Polar", service_uuid="180d")

    @pytest.mark.asyncio
    async def test_scan_tolerates_missing_rssi_and_skips_inactive_disconnect(self) -> None:
        """Scan tolerates missing RSSI attributes and disconnect skips inactive clients."""
        scanner = _StubBleakScanner(
            [SimpleNamespace(name="Polar Verity", address="11:22:33:44:55:66")]
        )
        created_clients: list[_StubBleakClient] = []

        def _client_factory(address: str) -> _StubBleakClient:
            """Create a stub client that remains disconnected after connect."""
            client = _StubBleakClient(address, connected_after_connect=False)
            created_clients.append(client)
            return client

        with _swap_attrs(
            ble_transport,
            HAS_BLEAK=True,
            BleakClient=_client_factory,
            BleakScanner=scanner,
        ):
            transport = ble_transport.BLETransport(name_filter="Polar")
            results = await transport.scan(timeout_s=1.0)
            assert results == [
                {"name": "Polar Verity", "address": "11:22:33:44:55:66", "rssi": None}
            ]
            assert scanner.calls == [1.0]

            await transport.connect("11:22:33:44:55:66")
            assert transport.is_connected is False
            await transport.disconnect()
            assert len(created_clients) == 1
            assert created_clients[0].connect_calls == 1
            assert created_clients[0].disconnect_calls == 0
            assert transport._client is None

    @pytest.mark.asyncio
    @pytest.mark.parametrize("name_filter", [None, "Polar"])
    async def test_scan_maps_real_device_records_and_filters_names(
        self, name_filter: str | None
    ) -> None:
        """Real SDK device records traverse the public scan's mapping and name filter."""
        from bleak import BleakScanner
        from bleak.backends.device import BLEDevice

        assert ble_transport.HAS_BLEAK
        devices = [
            BLEDevice("AA:BB:CC:DD:EE:01", "Polar H10", {}),
            BLEDevice("AA:BB:CC:DD:EE:02", None, {}),
            BLEDevice("AA:BB:CC:DD:EE:03", "Other device", {}),
        ]
        timeouts: list[float] = []

        async def _discover(*, timeout: float = 5.0) -> list[BLEDevice]:
            """Record timeout and emit real bleak BLEDevice records."""
            timeouts.append(timeout)
            return list(devices)

        with _swap_attrs(BleakScanner, discover=_discover):
            results = await ble_transport.BLETransport(name_filter=name_filter).scan(timeout_s=2.0)

        expected = [
            {"name": "Polar H10", "address": "AA:BB:CC:DD:EE:01", "rssi": None},
            {"name": "", "address": "AA:BB:CC:DD:EE:02", "rssi": None},
            {"name": "Other device", "address": "AA:BB:CC:DD:EE:03", "rssi": None},
        ]
        assert results == (expected if name_filter is None else expected[:1])
        assert timeouts == [2.0]

    @pytest.mark.asyncio
    async def test_connect_and_disconnect_lifecycle_with_stub_bleak(self) -> None:
        """Connecting marks the transport active and disconnecting releases the client."""
        scanner = _StubBleakScanner(
            [_StubBleDevice(name="TestDevice", address="AA:BB:CC:DD:EE:FF", rssi=-50)]
        )
        created_clients: list[_StubBleakClient] = []

        def _client_factory(address: str) -> _StubBleakClient:
            """Create an active stub client for lifecycle assertions."""
            client = _StubBleakClient(address, connected_after_connect=True)
            created_clients.append(client)
            return client

        with _swap_attrs(
            ble_transport,
            HAS_BLEAK=True,
            BleakClient=_client_factory,
            BleakScanner=scanner,
        ):
            transport = ble_transport.BLETransport(name_filter="Test")
            assert transport.is_connected is False

            results = await transport.scan(timeout_s=2.0)
            assert results == [{"name": "TestDevice", "address": "AA:BB:CC:DD:EE:FF", "rssi": -50}]

            await transport.connect("AA:BB:CC:DD:EE:FF")
            assert transport.is_connected is True

            await transport.disconnect()
            assert transport.is_connected is False
            assert transport._client is None
            assert len(created_clients) == 1
            assert created_clients[0].connect_calls == 1
            assert created_clients[0].disconnect_calls == 1

    @pytest.mark.asyncio
    async def test_disconnect_when_not_connected(self) -> None:
        """Disconnecting without an active client leaves the transport clean."""
        with _swap_attrs(
            ble_transport,
            HAS_BLEAK=True,
            BleakClient=_StubBleakClient,
            BleakScanner=_StubBleakScanner([]),
        ):
            transport = ble_transport.BLETransport()
            await transport.disconnect()
            assert transport._client is None

    @pytest.mark.asyncio
    async def test_scan_filters_by_name(self) -> None:
        """Scan keeps only devices whose name contains the configured substring."""
        scanner = _StubBleakScanner(
            [
                _StubBleDevice(name="Polar H10", address="11:22:33:44:55:66", rssi=-60),
                _StubBleDevice(name="Other Device", address="AA:BB:CC:DD:EE:FF", rssi=-70),
                _StubBleDevice(name=None, address="FF:FF:FF:FF:FF:FF", rssi=-80),
            ]
        )

        with _swap_attrs(
            ble_transport,
            HAS_BLEAK=True,
            BleakClient=_StubBleakClient,
            BleakScanner=scanner,
        ):
            transport = ble_transport.BLETransport(name_filter="Polar")
            results = await transport.scan()
            assert results == [{"name": "Polar H10", "address": "11:22:33:44:55:66", "rssi": -60}]

    @pytest.mark.asyncio
    async def test_scan_no_filter(self) -> None:
        """Scan without a name filter returns unnamed devices with an empty name."""
        scanner = _StubBleakScanner(
            [_StubBleDevice(name=None, address="AA:BB:CC:DD:EE:FF", rssi=-50)]
        )

        with _swap_attrs(
            ble_transport,
            HAS_BLEAK=True,
            BleakClient=_StubBleakClient,
            BleakScanner=scanner,
        ):
            transport = ble_transport.BLETransport()
            results = await transport.scan()
            assert results == [{"name": "", "address": "AA:BB:CC:DD:EE:FF", "rssi": -50}]
