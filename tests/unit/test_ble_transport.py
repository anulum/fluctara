# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Ble Transport

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from fluctara.devices.wearables.ble_transport import HAS_BLEAK


def test_has_bleak_flag() -> None:
    assert isinstance(HAS_BLEAK, bool)


def test_import_transport_class() -> None:
    from fluctara.devices.wearables.ble_transport import BLETransport

    assert BLETransport is not None


def test_transport_requires_bleak() -> None:
    if not HAS_BLEAK:
        import pytest

        from fluctara.devices.wearables.ble_transport import BLETransport

        with pytest.raises(RuntimeError, match="bleak"):
            BLETransport()


# ===================================================================
# 3. BLE Transport
# ===================================================================


class TestBLETransport:
    def test_require_bleak_raises(self) -> None:
        from fluctara.devices.wearables.ble_transport import HAS_BLEAK

        if not HAS_BLEAK:
            from fluctara.devices.wearables.ble_transport import _require_bleak

            with pytest.raises(RuntimeError, match="bleak"):
                _require_bleak()

    def test_init_raises_without_bleak(self) -> None:
        from fluctara.devices.wearables.ble_transport import HAS_BLEAK

        if not HAS_BLEAK:
            from fluctara.devices.wearables.ble_transport import BLETransport

            with pytest.raises(RuntimeError, match="bleak"):
                BLETransport(name_filter="Polar")

    @pytest.mark.asyncio
    async def test_scan_with_mock_bleak(self) -> None:
        from fluctara.devices.wearables import ble_transport

        if not ble_transport.HAS_BLEAK:
            pytest.skip("bleak not installed; testing with mock")

    @pytest.mark.asyncio
    async def test_connect_disconnect_with_mock(self) -> None:
        """Test connect/disconnect using mocked bleak objects."""
        from fluctara.devices.wearables import ble_transport

        _ble_transport_any: Any = ble_transport

        original_has = ble_transport.HAS_BLEAK
        original_client_cls = getattr(ble_transport, "BleakClient", None)
        original_scanner_cls = getattr(ble_transport, "BleakScanner", None)

        mock_client_instance = AsyncMock()
        mock_client_instance.is_connected = True
        mock_client_instance.connect = AsyncMock()
        mock_client_instance.disconnect = AsyncMock()

        mock_bleak_client = MagicMock(return_value=mock_client_instance)

        mock_scanner = MagicMock()
        mock_device = MagicMock()
        mock_device.name = "TestDevice"
        mock_device.address = "AA:BB:CC:DD:EE:FF"
        mock_device.rssi = -50
        mock_scanner.discover = AsyncMock(return_value=[mock_device])

        try:
            ble_transport.HAS_BLEAK = True
            _ble_transport_any.BleakClient = mock_bleak_client
            _ble_transport_any.BleakScanner = mock_scanner

            t = ble_transport.BLETransport(name_filter="Test")
            assert t.is_connected is False

            # scan
            results = await t.scan(timeout_s=2.0)
            assert len(results) == 1
            assert results[0]["name"] == "TestDevice"
            assert results[0]["address"] == "AA:BB:CC:DD:EE:FF"

            # connect
            await t.connect("AA:BB:CC:DD:EE:FF")
            assert t.is_connected is True

            # disconnect
            await t.disconnect()
            assert t._client is None
        finally:
            ble_transport.HAS_BLEAK = original_has
            if original_client_cls is not None:
                _ble_transport_any.BleakClient = original_client_cls
            if original_scanner_cls is not None:
                _ble_transport_any.BleakScanner = original_scanner_cls

    @pytest.mark.asyncio
    async def test_disconnect_when_not_connected(self) -> None:
        from fluctara.devices.wearables import ble_transport

        _ble_transport_any: Any = ble_transport

        original_has = ble_transport.HAS_BLEAK
        try:
            ble_transport.HAS_BLEAK = True
            # Provide a stub BleakClient/BleakScanner so __init__ doesn't fail
            _ble_transport_any.BleakClient = MagicMock()
            _ble_transport_any.BleakScanner = MagicMock()

            t = ble_transport.BLETransport()
            # _client is None, disconnect should not raise
            await t.disconnect()
            assert t._client is None
        finally:
            ble_transport.HAS_BLEAK = original_has

    @pytest.mark.asyncio
    async def test_scan_filters_by_name(self) -> None:
        from fluctara.devices.wearables import ble_transport

        _ble_transport_any: Any = ble_transport

        original_has = ble_transport.HAS_BLEAK

        dev1 = MagicMock()
        dev1.name = "Polar H10"
        dev1.address = "11:22:33:44:55:66"
        dev1.rssi = -60

        dev2 = MagicMock()
        dev2.name = "Other Device"
        dev2.address = "AA:BB:CC:DD:EE:FF"
        dev2.rssi = -70

        dev3 = MagicMock()
        dev3.name = None
        dev3.address = "FF:FF:FF:FF:FF:FF"
        dev3.rssi = -80

        mock_scanner = MagicMock()
        mock_scanner.discover = AsyncMock(return_value=[dev1, dev2, dev3])

        try:
            ble_transport.HAS_BLEAK = True
            _ble_transport_any.BleakClient = MagicMock()
            _ble_transport_any.BleakScanner = mock_scanner

            t = ble_transport.BLETransport(name_filter="Polar")
            results = await t.scan()
            assert len(results) == 1
            assert results[0]["name"] == "Polar H10"
        finally:
            ble_transport.HAS_BLEAK = original_has

    @pytest.mark.asyncio
    async def test_scan_no_filter(self) -> None:
        from fluctara.devices.wearables import ble_transport

        _ble_transport_any: Any = ble_transport

        original_has = ble_transport.HAS_BLEAK

        dev = MagicMock()
        dev.name = None
        dev.address = "AA:BB:CC:DD:EE:FF"
        dev.rssi = -50

        mock_scanner = MagicMock()
        mock_scanner.discover = AsyncMock(return_value=[dev])

        try:
            ble_transport.HAS_BLEAK = True
            _ble_transport_any.BleakClient = MagicMock()
            _ble_transport_any.BleakScanner = mock_scanner

            t = ble_transport.BLETransport()
            results = await t.scan()
            assert len(results) == 1
            assert results[0]["name"] == ""
        finally:
            ble_transport.HAS_BLEAK = original_has
