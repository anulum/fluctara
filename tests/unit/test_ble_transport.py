# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bluetooth LE advertisement and connection checks
"""Check public device selection on Bleak records and UUID formats."""

from __future__ import annotations

import pytest
from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData

from fluctara.devices.wearables.ble_transport import HAS_BLEAK, BLETransport, bluetooth_uuid

_HEART_RATE = "0000180d-0000-1000-8000-00805f9b34fb"
_BATTERY = "0000180f-0000-1000-8000-00805f9b34fb"
_Record = tuple[BLEDevice, AdvertisementData]


def _advertisements() -> dict[str, _Record]:
    """Include an alias, a name available only over the air and an anonymous device."""
    records = {}
    for address, alias, local, services, rssi in (
        ("FA:BC:DE:34:56:71", "Polar H10", "H10", [_HEART_RATE, _BATTERY], -60),
        ("FA:BC:DE:34:56:72", None, "Polar Verity", [_BATTERY], -68),
        ("FA:BC:DE:34:56:73", None, None, [], -79),
        ("FA:BC:DE:34:56:74", "Chest band", None, [_HEART_RATE.upper()], -83),
    ):
        records[address] = (
            BLEDevice(address, alias, {}),
            AdvertisementData(
                local_name=local,
                manufacturer_data={},
                service_data={},
                service_uuids=services,
                tx_power=None,
                rssi=rssi,
                platform_data=(),
            ),
        )
    return records


def test_match_bleak_advertisement_snapshot() -> None:
    """Read names and signal strengths from the same discovery snapshot."""
    records = _advertisements()
    expected = [
        {"name": "Polar H10", "address": "FA:BC:DE:34:56:71", "rssi": -60},
        {"name": "Polar Verity", "address": "FA:BC:DE:34:56:72", "rssi": -68},
        {"name": "", "address": "FA:BC:DE:34:56:73", "rssi": -79},
        {"name": "Chest band", "address": "FA:BC:DE:34:56:74", "rssi": -83},
    ]
    assert HAS_BLEAK is True
    transport = BLETransport()
    assert not transport.is_connected
    assert transport.matching_devices(records) == expected
    assert BLETransport("Polar").matching_devices(records) == expected[:2]
    assert BLETransport("polar").matching_devices(records) == []
    assert BLETransport("H10").matching_devices({}) == []


@pytest.mark.parametrize("uuid", ["180D", "0000180d", _HEART_RATE.upper(), 0x180D])
def test_service_and_name_must_both_match(uuid: str | int) -> None:
    """Normalise short and full UUIDs before selecting a service from the advertised list."""
    records = _advertisements()
    selected = BLETransport(service_uuid=uuid).matching_devices(records)
    assert [entry["name"] for entry in selected] == ["Polar H10", "Chest band"]
    assert BLETransport("Polar", uuid).matching_devices(records) == selected[:1]
    assert BLETransport("Verity", uuid).matching_devices(records) == []


@pytest.mark.parametrize("service", ["not-a-service", "0_0D", True, -1, 1 << 32])
def test_invalid_service_uuid(service: str | int) -> None:
    """Reject an invalid UUID before starting discovery."""
    with pytest.raises(ValueError):
        BLETransport(service_uuid=service)


def test_assigned_number_boundaries_and_custom_uuid() -> None:
    """Preserve every bit of assigned numbers and manufacturer-defined UUIDs."""
    assert bluetooth_uuid(0) == "00000000-0000-1000-8000-00805f9b34fb"
    assert bluetooth_uuid(0xFFFFFFFF) == "ffffffff-0000-1000-8000-00805f9b34fb"
    custom = "3edb43f7-781b-4fc7-ad8e-cf66c4dbd3ae"
    assert bluetooth_uuid(custom.upper()) == custom


async def test_disconnect_before_connect() -> None:
    """Allow cleanup after setup stops before a connection is attempted."""
    transport = BLETransport()
    await transport.disconnect()
    assert not transport.is_connected
