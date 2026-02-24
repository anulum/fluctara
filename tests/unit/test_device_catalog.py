# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fluctara.devices.catalog import (
    DEVICE_CATALOG,
    DeviceCategory,
    DeviceInfo,
    DeviceType,
)


def test_all_device_types_in_catalog():
    for dt in DeviceType:
        assert dt in DEVICE_CATALOG, f"{dt} missing from DEVICE_CATALOG"


def test_device_info_fields_valid():
    for dt, info in DEVICE_CATALOG.items():
        assert isinstance(info, DeviceInfo)
        assert info.device_type is dt
        assert info.display_name
        assert isinstance(info.board_id, int)


def test_eeg_devices_have_channels():
    for info in DEVICE_CATALOG.values():
        if info.category is DeviceCategory.EEG:
            assert len(info.eeg_channels) > 0
            assert info.sample_rate > 0


def test_hr_devices_have_no_eeg_channels():
    for info in DEVICE_CATALOG.values():
        if info.category is DeviceCategory.HR:
            assert len(info.eeg_channels) == 0
