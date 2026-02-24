# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fluctara.devices.catalog import DEVICE_CATALOG, DeviceCategory, DeviceType
from fluctara.devices.wearables.base import WearableAdapter
from fluctara.devices.wearables.generic_hr import GenericHRAdapter
from fluctara.devices.wearables.oura import OuraAdapter
from fluctara.devices.wearables.whoop import WHOOPAdapter


def test_oura_adapter_init():
    info = DEVICE_CATALOG[DeviceType.OURA_RING]
    adapter = OuraAdapter(info)
    assert adapter.device_info.display_name == "Oura Ring"
    assert not adapter.is_connected


def test_whoop_adapter_init():
    info = DEVICE_CATALOG[DeviceType.WHOOP_BAND]
    adapter = WHOOPAdapter(info)
    assert adapter.device_info.display_name == "WHOOP Band"


def test_generic_hr_adapter_init():
    info = DEVICE_CATALOG[DeviceType.GENERIC_BLE_HR]
    adapter = GenericHRAdapter(info)
    assert adapter.device_info.display_name == "Generic BLE Heart Rate"


def test_parse_hr_8bit():
    data = bytes([0x00, 72])
    result = WearableAdapter.parse_hr_notification(data)
    assert result["hr_bpm"] == 72
    assert result["rr_intervals_ms"] == []


def test_parse_hr_16bit_with_rr():
    # flags: 16-bit HR (0x01) + RR present (0x10) = 0x11
    hr_low, hr_high = 140, 0
    rr_low, rr_high = 0, 4  # 1024 raw = 1000ms
    data = bytes([0x11, hr_low, hr_high, rr_low, rr_high])
    result = WearableAdapter.parse_hr_notification(data)
    assert result["hr_bpm"] == 140
    assert len(result["rr_intervals_ms"]) == 1
    assert abs(result["rr_intervals_ms"][0] - 1000.0) < 1.0


def test_catalog_includes_wearables():
    wearable_types = [
        DeviceType.OURA_RING,
        DeviceType.WHOOP_BAND,
        DeviceType.GENERIC_BLE_HR,
    ]
    for dt in wearable_types:
        assert dt in DEVICE_CATALOG
        assert DEVICE_CATALOG[dt].category == DeviceCategory.WEARABLE


def test_base_adapter_properties():
    info = DEVICE_CATALOG[DeviceType.GENERIC_BLE_HR]
    adapter = WearableAdapter(info)
    assert not adapter.is_connected
    assert adapter.device_info is info
