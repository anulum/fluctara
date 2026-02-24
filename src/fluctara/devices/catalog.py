# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Device type catalog — board IDs, channel maps, sample rates."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum


class DeviceType(Enum):
    SYNTHETIC_EEG = "synthetic_eeg"
    OPENBCI_CYTON = "openbci_cyton"
    MUSE_2 = "muse_2"
    MUSE_S = "muse_s"
    NEUROSITY_CROWN = "neurosity_crown"
    SYNTHETIC_HR = "synthetic_hr"
    OURA_RING = "oura_ring"
    WHOOP_BAND = "whoop_band"
    GENERIC_BLE_HR = "generic_ble_hr"


class DeviceCategory(Enum):
    EEG = "eeg"
    HR = "hr"
    WEARABLE = "wearable"


@dataclass(frozen=True)
class DeviceInfo:
    device_type: DeviceType
    category: DeviceCategory
    board_id: int
    eeg_channels: tuple[int, ...]
    sample_rate: int
    display_name: str


DEVICE_CATALOG: dict[DeviceType, DeviceInfo] = {
    DeviceType.SYNTHETIC_EEG: DeviceInfo(
        device_type=DeviceType.SYNTHETIC_EEG,
        category=DeviceCategory.EEG,
        board_id=-1,
        eeg_channels=(0, 1, 2, 3, 4, 5, 6, 7),
        sample_rate=256,
        display_name="Synthetic EEG",
    ),
    DeviceType.OPENBCI_CYTON: DeviceInfo(
        device_type=DeviceType.OPENBCI_CYTON,
        category=DeviceCategory.EEG,
        board_id=0,
        eeg_channels=(1, 2, 3, 4, 5, 6, 7, 8),
        sample_rate=250,
        display_name="OpenBCI Cyton",
    ),
    DeviceType.MUSE_2: DeviceInfo(
        device_type=DeviceType.MUSE_2,
        category=DeviceCategory.EEG,
        board_id=22,
        eeg_channels=(1, 2, 3, 4),
        sample_rate=256,
        display_name="Muse 2",
    ),
    DeviceType.MUSE_S: DeviceInfo(
        device_type=DeviceType.MUSE_S,
        category=DeviceCategory.EEG,
        board_id=21,
        eeg_channels=(1, 2, 3, 4),
        sample_rate=256,
        display_name="Muse S",
    ),
    DeviceType.NEUROSITY_CROWN: DeviceInfo(
        device_type=DeviceType.NEUROSITY_CROWN,
        category=DeviceCategory.EEG,
        board_id=25,
        eeg_channels=(0, 1, 2, 3, 4, 5, 6, 7),
        sample_rate=256,
        display_name="Neurosity Crown",
    ),
    DeviceType.SYNTHETIC_HR: DeviceInfo(
        device_type=DeviceType.SYNTHETIC_HR,
        category=DeviceCategory.HR,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Synthetic Heart Rate",
    ),
    DeviceType.OURA_RING: DeviceInfo(
        device_type=DeviceType.OURA_RING,
        category=DeviceCategory.WEARABLE,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Oura Ring",
    ),
    DeviceType.WHOOP_BAND: DeviceInfo(
        device_type=DeviceType.WHOOP_BAND,
        category=DeviceCategory.WEARABLE,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="WHOOP Band",
    ),
    DeviceType.GENERIC_BLE_HR: DeviceInfo(
        device_type=DeviceType.GENERIC_BLE_HR,
        category=DeviceCategory.WEARABLE,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Generic BLE Heart Rate",
    ),
}
