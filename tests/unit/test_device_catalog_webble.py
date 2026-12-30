# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Web Bluetooth device catalogue capability tests
"""Verify device catalogue truth for Chromium Web Bluetooth Polar H10 PMD and Muse 2/S drivers."""

from __future__ import annotations

from fluctara.devices.catalog import (
    DEVICE_CATALOG,
    DeviceTransport,
    DeviceType,
    IntegrationStatus,
)


def test_polar_h10_and_muse_web_bluetooth_paths_match_browser_drivers() -> None:
    """Polar H10, Verity Sense, Muse 2/S and Bluetooth SIG drivers advertise Web BLE."""
    expected = {
        DeviceType.POLAR_H10: (130, False),
        DeviceType.POLAR_VERITY: (55, False),
        DeviceType.MUSE_2: (256, True),
        DeviceType.MUSE_S: (256, True),
        DeviceType.GENERIC_BLE_HR: (1, False),
        DeviceType.GENERIC_BLE_PLX: (1, False),
        DeviceType.GENERIC_BLE_THERMOMETER: (1, False),
    }
    for device_type, (sample_rate, server_connectable) in expected.items():
        info = DEVICE_CATALOG[device_type]
        assert info.sample_rate == sample_rate
        assert info.server_connectable is server_connectable
        ble_paths = [p for p in info.paths if p.transport is DeviceTransport.WEB_BLUETOOTH]
        assert len(ble_paths) == 1
        assert ble_paths[0].status is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED


def test_advertised_browser_bluetooth_paths_match_the_pairing_controls() -> None:
    """Only models that ship a browser control may advertise Web Bluetooth as implemented."""
    available = {
        device_type
        for device_type, info in DEVICE_CATALOG.items()
        for path in info.paths
        if path.transport is DeviceTransport.WEB_BLUETOOTH
        and path.status is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED
    }
    assert available == {
        DeviceType.POLAR_H10,
        DeviceType.POLAR_VERITY,
        DeviceType.MUSE_2,
        DeviceType.MUSE_S,
        DeviceType.GENERIC_BLE_HR,
        DeviceType.GENERIC_BLE_PLX,
        DeviceType.GENERIC_BLE_THERMOMETER,
        DeviceType.OPENBCI_GANGLION,
    }


def test_polar_verity_sense_advertises_optical_pmd_and_never_claims_ecg() -> None:
    """Polar Verity Sense advertises optical PPG/PPI/52 Hz ACC and never claims ECG."""
    info = DEVICE_CATALOG[DeviceType.POLAR_VERITY]
    assert info.sample_rate == 55
    ble_paths = [p for p in info.paths if p.transport is DeviceTransport.WEB_BLUETOOTH]
    assert len(ble_paths) == 1
    assert ble_paths[0].status is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED
    req = ble_paths[0].requirement.lower()
    assert "ecg" not in req
    assert "ppg" in req and "ppi" in req and "52 hz" in req
    assert info.server_connectable is False
