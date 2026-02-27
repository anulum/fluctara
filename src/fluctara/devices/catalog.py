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
    # Neuro (EEG / fNIRS)
    SYNTHETIC_EEG = "synthetic_eeg"
    OPENBCI_CYTON = "openbci_cyton"
    MUSE_2 = "muse_2"
    MUSE_S = "muse_s"
    NEUROSITY_CROWN = "neurosity_crown"
    EMOTIV_EPOC_X = "emotiv_epoc_x"
    EMOTIV_INSIGHT = "emotiv_insight"
    FOCUSCALM = "focuscalm"
    MENDI_FNIRS = "mendi_fnirs"
    # Wearables (HR / fitness / cloud API)
    SYNTHETIC_HR = "synthetic_hr"
    OURA_RING = "oura_ring"
    WHOOP_BAND = "whoop_band"
    GENERIC_BLE_HR = "generic_ble_hr"
    POLAR_H10 = "polar_h10"
    POLAR_VERITY = "polar_verity"
    FITBIT = "fitbit"
    GARMIN = "garmin"
    SAMSUNG_HEALTH = "samsung_health"
    HUAWEI_HEALTH = "huawei_health"
    APPLE_WATCH = "apple_watch"
    WITHINGS = "withings"
    EIGHTSLEEP = "eightsleep"
    TERRA_UNIFIED = "terra_unified"
    # Biofeedback
    EMOTIBIT = "emotibit"
    HEARTMATH = "heartmath"
    SPIRE = "spire"
    LIEF = "lief"
    APOLLO_NEURO = "apollo_neuro"
    # Metabolic (CGM)
    DEXCOM = "dexcom"
    FREESTYLE_LIBRE = "freestyle_libre"


class DeviceCategory(Enum):
    EEG = "eeg"
    FNIRS = "fnirs"
    HR = "hr"
    WEARABLE = "wearable"
    BIOFEEDBACK = "biofeedback"
    HAPTIC = "haptic"
    METABOLIC = "metabolic"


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
    DeviceType.EMOTIV_EPOC_X: DeviceInfo(
        device_type=DeviceType.EMOTIV_EPOC_X,
        category=DeviceCategory.EEG,
        board_id=-1,
        eeg_channels=tuple(range(14)),
        sample_rate=256,
        display_name="Emotiv EPOC X",
    ),
    DeviceType.EMOTIV_INSIGHT: DeviceInfo(
        device_type=DeviceType.EMOTIV_INSIGHT,
        category=DeviceCategory.EEG,
        board_id=-1,
        eeg_channels=(0, 1, 2, 3, 4),
        sample_rate=128,
        display_name="Emotiv Insight",
    ),
    DeviceType.FOCUSCALM: DeviceInfo(
        device_type=DeviceType.FOCUSCALM,
        category=DeviceCategory.EEG,
        board_id=44,
        eeg_channels=(0, 1),
        sample_rate=512,
        display_name="FocusCalm",
    ),
    DeviceType.MENDI_FNIRS: DeviceInfo(
        device_type=DeviceType.MENDI_FNIRS,
        category=DeviceCategory.FNIRS,
        board_id=-1,
        eeg_channels=(),
        sample_rate=10,
        display_name="Mendi fNIRS",
    ),
    DeviceType.POLAR_H10: DeviceInfo(
        device_type=DeviceType.POLAR_H10,
        category=DeviceCategory.HR,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Polar H10",
    ),
    DeviceType.POLAR_VERITY: DeviceInfo(
        device_type=DeviceType.POLAR_VERITY,
        category=DeviceCategory.HR,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Polar Verity Sense",
    ),
    DeviceType.FITBIT: DeviceInfo(
        device_type=DeviceType.FITBIT,
        category=DeviceCategory.WEARABLE,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Fitbit",
    ),
    DeviceType.GARMIN: DeviceInfo(
        device_type=DeviceType.GARMIN,
        category=DeviceCategory.WEARABLE,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Garmin",
    ),
    DeviceType.SAMSUNG_HEALTH: DeviceInfo(
        device_type=DeviceType.SAMSUNG_HEALTH,
        category=DeviceCategory.WEARABLE,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Samsung Health",
    ),
    DeviceType.HUAWEI_HEALTH: DeviceInfo(
        device_type=DeviceType.HUAWEI_HEALTH,
        category=DeviceCategory.WEARABLE,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Huawei Health",
    ),
    DeviceType.APPLE_WATCH: DeviceInfo(
        device_type=DeviceType.APPLE_WATCH,
        category=DeviceCategory.WEARABLE,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Apple Watch",
    ),
    DeviceType.WITHINGS: DeviceInfo(
        device_type=DeviceType.WITHINGS,
        category=DeviceCategory.WEARABLE,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Withings",
    ),
    DeviceType.EIGHTSLEEP: DeviceInfo(
        device_type=DeviceType.EIGHTSLEEP,
        category=DeviceCategory.WEARABLE,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Eight Sleep",
    ),
    DeviceType.TERRA_UNIFIED: DeviceInfo(
        device_type=DeviceType.TERRA_UNIFIED,
        category=DeviceCategory.WEARABLE,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Terra (Unified API)",
    ),
    DeviceType.EMOTIBIT: DeviceInfo(
        device_type=DeviceType.EMOTIBIT,
        category=DeviceCategory.BIOFEEDBACK,
        board_id=-1,
        eeg_channels=(),
        sample_rate=25,
        display_name="EmotiBit",
    ),
    DeviceType.HEARTMATH: DeviceInfo(
        device_type=DeviceType.HEARTMATH,
        category=DeviceCategory.BIOFEEDBACK,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="HeartMath",
    ),
    DeviceType.SPIRE: DeviceInfo(
        device_type=DeviceType.SPIRE,
        category=DeviceCategory.BIOFEEDBACK,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Spire",
    ),
    DeviceType.LIEF: DeviceInfo(
        device_type=DeviceType.LIEF,
        category=DeviceCategory.BIOFEEDBACK,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Lief",
    ),
    DeviceType.APOLLO_NEURO: DeviceInfo(
        device_type=DeviceType.APOLLO_NEURO,
        category=DeviceCategory.HAPTIC,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Apollo Neuro",
    ),
    DeviceType.DEXCOM: DeviceInfo(
        device_type=DeviceType.DEXCOM,
        category=DeviceCategory.METABOLIC,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Dexcom CGM",
    ),
    DeviceType.FREESTYLE_LIBRE: DeviceInfo(
        device_type=DeviceType.FREESTYLE_LIBRE,
        category=DeviceCategory.METABOLIC,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="FreeStyle Libre",
    ),
}
