# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Catalog
"""Device type catalog — board IDs, channel maps, sample rates and integration truth.

Each device lists the paths by which it could reach FLUCTARA and, for each path, what
exists today. Only a path whose status is ``adapter_implemented_unqualified`` has code
that can reach the device; no path is ``hardware_qualified`` until a qualification
record exists. A catalogue entry is a description, never evidence that a device works.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType

from fluctara.devices.provider_endpoints import requirement as provider_requirement

#: BrainFlow's board identifier for its in-process synthetic board.
SYNTHETIC_BOARD_ID = -1


class DeviceType(Enum):
    """Catalogue identifier of a device type."""

    # Neuro (EEG / fNIRS)
    SYNTHETIC_EEG = "synthetic_eeg"
    OPENBCI_CYTON = "openbci_cyton"
    OPENBCI_CYTON_DAISY = "openbci_cyton_daisy"
    OPENBCI_GANGLION = "openbci_ganglion"
    OPENBCI_GANGLION_NATIVE = "openbci_ganglion_native"
    NEUROPAWN_KNIGHT = "neuropawn_knight"
    NEUROPAWN_KNIGHT_IMU = "neuropawn_knight_imu"
    MENTALAB_EXPLORE_4 = "mentalab_explore_4"
    MENTALAB_EXPLORE_8 = "mentalab_explore_8"
    MENTALAB_EXPLORE_PLUS_8 = "mentalab_explore_plus_8"
    MENTALAB_EXPLORE_PLUS_32 = "mentalab_explore_plus_32"
    MUSE_2 = "muse_2"
    MUSE_S = "muse_s"
    MUSE_S_BLED = "muse_s_bled"
    MUSE_2_BLED = "muse_2_bled"
    MUSE_2016 = "muse_2016"
    MUSE_2016_BLED = "muse_2016_bled"
    ENOPHONE = "enophone"
    PIEEG = "pieeg"
    SYNCHRONI_TRIO = "synchroni_trio"
    SYNCHRONI_OCTO = "synchroni_octo"
    OB5000MAX = "ob5000max"
    SYNCHRONI_NEO = "synchroni_neo"
    SYNCHRONI_UNO = "synchroni_uno"
    OB3000 = "ob3000"
    ANT_NEURO_EE_410 = "ant_neuro_ee_410"
    ANT_NEURO_EE_411 = "ant_neuro_ee_411"
    ANT_NEURO_EE_430 = "ant_neuro_ee_430"
    ANT_NEURO_EE_211 = "ant_neuro_ee_211"
    ANT_NEURO_EE_212 = "ant_neuro_ee_212"
    ANT_NEURO_EE_213 = "ant_neuro_ee_213"
    ANT_NEURO_EE_214 = "ant_neuro_ee_214"
    ANT_NEURO_EE_215 = "ant_neuro_ee_215"
    ANT_NEURO_EE_221 = "ant_neuro_ee_221"
    ANT_NEURO_EE_222 = "ant_neuro_ee_222"
    ANT_NEURO_EE_223 = "ant_neuro_ee_223"
    ANT_NEURO_EE_224 = "ant_neuro_ee_224"
    ANT_NEURO_EE_225 = "ant_neuro_ee_225"
    ANT_NEURO_EE_511 = "ant_neuro_ee_511"
    NEUROSITY_CROWN = "neurosity_crown"
    UNICORN_HYBRID_BLACK = "unicorn_hybrid_black"
    BRAINBIT = "brainbit"
    BRAINBIT_BLED = "brainbit_bled"
    CALLIBRI_EEG = "callibri_eeg"
    CALLIBRI_EMG = "callibri_emg"
    CALLIBRI_ECG = "callibri_ecg"
    FREEEEG32 = "freeeeg32"
    FREEEEG128 = "freeeeg128"
    IRONBCI_32 = "ironbci_32"
    EMOTIV_EPOC_X = "emotiv_epoc_x"
    EMOTIV_INSIGHT = "emotiv_insight"
    FOCUSCALM = "focuscalm"
    MENDI_FNIRS = "mendi_fnirs"
    LSL_STREAM = "lsl_stream"
    # Wearables (HR / fitness / cloud API)
    SYNTHETIC_HR = "synthetic_hr"
    OURA_RING = "oura_ring"
    WHOOP_BAND = "whoop_band"
    GENERIC_BLE_HR = "generic_ble_hr"
    GENERIC_BLE_PLX = "generic_ble_plx"
    GENERIC_BLE_THERMOMETER = "generic_ble_thermometer"
    POLAR_H10 = "polar_h10"
    POLAR_VERITY = "polar_verity"
    MOVESENSE_HR2 = "movesense_hr2"
    MOVESENSE_FLASH = "movesense_flash"
    FITBIT = "fitbit"
    GARMIN = "garmin"
    SAMSUNG_HEALTH = "samsung_health"
    HUAWEI_HEALTH = "huawei_health"
    APPLE_WATCH = "apple_watch"
    WITHINGS = "withings"
    EIGHTSLEEP = "eightsleep"
    TERRA_UNIFIED = "terra_unified"
    # Biofeedback
    GFORCE_PRO = "gforce_pro"
    GFORCE_DUAL = "gforce_dual"
    EMOTIBIT = "emotibit"
    SHIMMER3_GSR_PLUS = "shimmer3_gsr_plus"
    HEARTMATH = "heartmath"
    SPIRE = "spire"
    LIEF = "lief"
    APOLLO_NEURO = "apollo_neuro"
    # Metabolic (CGM)
    DEXCOM = "dexcom"
    FREESTYLE_LIBRE = "freestyle_libre"


class DeviceTransport(Enum):
    """How a device's data could reach FLUCTARA."""

    SYNTHETIC = "synthetic"
    BRAINFLOW_LOCAL = "brainflow_local"
    LSL_LOCAL = "lsl_local"
    WEB_BLUETOOTH = "web_bluetooth"
    WEB_SERIAL = "web_serial"
    WEB_USB = "web_usb"
    EMOTIV_CORTEX_LOCAL = "emotiv_cortex_local"
    CLOUD_OAUTH = "cloud_oauth"
    VENDOR_SDK = "vendor_sdk"
    COMPANION_APP = "companion_app"
    NONE = "none"


class IntegrationStatus(Enum):
    """What exists for one transport path, from strongest to weakest."""

    SIMULATED = "simulated_unqualified"
    ADAPTER_IMPLEMENTED_UNQUALIFIED = "adapter_implemented_unqualified"
    OPERATOR_ACCESS_REQUIRED = "operator_access_required"
    NOT_INTEGRATED = "not_integrated"


_STATUS_RANK = {
    IntegrationStatus.SIMULATED: 0,
    IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED: 1,
    IntegrationStatus.OPERATOR_ACCESS_REQUIRED: 2,
    IntegrationStatus.NOT_INTEGRATED: 3,
}


@dataclass(frozen=True)
class DevicePath:
    """One transport path to a device and what it needs.

    Attributes
    ----------
    transport : DeviceTransport
        Where the connection would run.
    status : IntegrationStatus
        What exists for this path today.
    requirement : str
        What the path needs, or why it is not integrated.
    """

    transport: DeviceTransport
    status: IntegrationStatus
    requirement: str


class DeviceCategory(Enum):
    """Kind of signal a device provides."""

    EEG = "eeg"
    FNIRS = "fnirs"
    HR = "hr"
    WEARABLE = "wearable"
    BIOFEEDBACK = "biofeedback"
    HAPTIC = "haptic"
    METABOLIC = "metabolic"


@dataclass(frozen=True)
class SynchroniRecording:
    """Default BrainFlow file layout for one OYMotion recorder."""

    device: DeviceType
    name: str
    eeg_count: int
    ecg: bool
    rate: int


# Checked 2026-12-26. Python calls ID 61 Pento. Use the stored descriptor name.
# https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp#L1061-L1117
SYNCHRONI_RECORDINGS = MappingProxyType(
    {
        58: SynchroniRecording(DeviceType.SYNCHRONI_TRIO, "Sync-Trio", 2, True, 250),
        59: SynchroniRecording(DeviceType.SYNCHRONI_OCTO, "Sync-Octo", 7, True, 250),
        60: SynchroniRecording(DeviceType.OB5000MAX, "OB5000MAX", 8, False, 250),
        61: SynchroniRecording(DeviceType.SYNCHRONI_NEO, "Sync-Neo", 8, False, 250),
        62: SynchroniRecording(DeviceType.SYNCHRONI_UNO, "Sync-Uno", 1, False, 250),
        63: SynchroniRecording(DeviceType.OB3000, "OB3000", 23, True, 500),
    }
)


@dataclass(frozen=True)
class DeviceInfo:
    """Catalogue description of one device type.

    ``board_id`` is a BrainFlow board identifier and is meaningful only for a
    ``brainflow_local`` path; ``-1`` elsewhere never selects BrainFlow's synthetic board.
    """

    device_type: DeviceType
    category: DeviceCategory
    board_id: int
    eeg_channels: tuple[int, ...]
    sample_rate: int
    display_name: str
    paths: tuple[DevicePath, ...] = ()
    channel_map: tuple[str, ...] = ()

    @property
    def integration(self) -> IntegrationStatus:
        """Return the strongest status among the device's paths."""
        if not self.paths:
            return IntegrationStatus.NOT_INTEGRATED
        return min((path.status for path in self.paths), key=_STATUS_RANK.__getitem__)

    @property
    def brainflow_connectable(self) -> bool:
        """Report whether a local BrainFlow adapter can open this device."""
        return any(
            path.transport is DeviceTransport.BRAINFLOW_LOCAL
            and path.status is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED
            for path in self.paths
        )

    @property
    def brainflow_replayable(self) -> bool:
        """Allow audited recordings without giving the original device live access."""
        recording = SYNCHRONI_RECORDINGS.get(self.board_id)
        if recording is not None:
            return self.device_type is recording.device
        return self.brainflow_connectable or (
            self.device_type is DeviceType.EMOTIBIT and self.board_id == 47
        )

    @property
    def lsl_connectable(self) -> bool:
        """Report whether a local LSL inlet adapter can open this device."""
        return any(
            path.transport is DeviceTransport.LSL_LOCAL
            and path.status is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED
            for path in self.paths
        )

    @property
    def server_connectable(self) -> bool:
        """Report whether this server process has an adapter that can reach the device."""
        return self.brainflow_connectable or self.lsl_connectable


def _synchroni(board: int, model: SynchroniRecording) -> DeviceInfo:
    """Identify the recording without inferring a device from the number of columns."""
    inputs = f"{model.eeg_count} EEG"
    if model.ecg:
        inputs += " and one ECG"
    return DeviceInfo(
        device_type=model.device,
        category=DeviceCategory.EEG,
        board_id=board,
        eeg_channels=tuple(range(1, model.eeg_count + 1)),
        sample_rate=model.rate,
        display_name=model.name,
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.NOT_INTEGRATED,
                f"Local file replay only. BrainFlow ID {board}, {inputs} at {model.rate} Hz. "
                "Use the original board ID. Live connection disabled.",
            ),
        ),
    )


def _knight(device: DeviceType, name: str, board: int, packet_bytes: int) -> DeviceInfo:
    """Describe the serial firmware variant selected by the operator."""
    return DeviceInfo(
        device_type=device,
        category=DeviceCategory.EEG,
        board_id=board,
        eeg_channels=tuple(range(1, 9)),
        sample_rate=125,
        display_name=name,
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                f"Select the USB serial port and confirm {packet_bytes}-byte packets at 125 Hz. "
                "Connecting enables all eight EEG inputs at gain 12. Allow ten seconds "
                "for startup. Verify the input configuration on the board.",
            ),
        ),
    )


def _mentalab(device: DeviceType, name: str, board: int, inputs: int) -> DeviceInfo:
    """Describe one full-width Explore board on the legacy Bluetooth driver."""
    return DeviceInfo(
        device_type=device,
        category=DeviceCategory.EEG,
        board_id=board,
        eeg_channels=tuple(range(1, inputs + 1)),
        sample_rate=250,
        display_name=name,
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Enter the paired classic Bluetooth MAC address. Use legacy packets with "
                f"all {inputs} inputs enabled at 250 Hz. Each defaults to EEG and can be "
                "assigned to EMG or ECG. BLE and USB are unsupported.",
            ),
        ),
    )


def _ant_neuro(
    device: DeviceType, model: str, board_id: int, eeg_count: int, rate: int
) -> DeviceInfo:
    """Describe nominal eego rows without interpreting their recording mode."""
    # Checked 2026-12-24. The driver copies volts or ohms into overlapping rows.
    # https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/third_party/ant_neuro/eemagine/sdk/amplifier.h#L165-L205
    # https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/ant_neuro/ant_neuro.cpp#L318-L364
    # https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/third_party/ant_neuro/LICENSE#L7-L42
    requirement = (
        "Recording and playback require a verified distinction between voltage "
        "(volts) and impedance (ohms), unit conversion and review of SDK terms."
    )
    # BrainFlow 5.24.0 brainflow_boards.cpp:573,641 repeats 55. The driver
    # indexes resistance_channels by position for reference and ground.
    if board_id in (31, 36):
        requirement += (
            " BrainFlow 5.24.0 lists impedance row 55 twice. Verify the reference "
            "and ground positions against the acquisition log."
        )
    return DeviceInfo(
        device_type=device,
        category=DeviceCategory.EEG if eeg_count else DeviceCategory.BIOFEEDBACK,
        board_id=board_id,
        eeg_channels=tuple(range(1, eeg_count + 1)),
        sample_rate=rate,
        display_name=f"ANT Neuro eego EE-{model}",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.NOT_INTEGRATED,
                requirement,
            ),
        ),
    )


DEVICE_CATALOG: dict[DeviceType, DeviceInfo] = {
    DeviceType.SYNTHETIC_EEG: DeviceInfo(
        device_type=DeviceType.SYNTHETIC_EEG,
        category=DeviceCategory.EEG,
        board_id=-1,
        eeg_channels=(0, 1, 2, 3, 4, 5, 6, 7),
        sample_rate=256,
        display_name="Synthetic EEG",
        paths=(
            DevicePath(
                DeviceTransport.SYNTHETIC,
                IntegrationStatus.SIMULATED,
                "Generated in the server process for testing; not a physical signal.",
            ),
        ),
    ),
    DeviceType.OPENBCI_CYTON: DeviceInfo(
        device_type=DeviceType.OPENBCI_CYTON,
        category=DeviceCategory.EEG,
        board_id=0,
        eeg_channels=(1, 2, 3, 4, 5, 6, 7, 8),
        sample_rate=250,
        display_name="OpenBCI Cyton",
        channel_map=("Fp1", "Fp2", "C3", "C4", "P7", "P8", "O1", "O2"),
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "The OpenBCI USB dongle serial port is required. Each input defaults to EEG. "
                "Assign EMG, ECG or EOG in its place for this connection.",
            ),
            DevicePath(
                DeviceTransport.WEB_SERIAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Browser Chromium Web Serial 33-byte ADS1299 binary driver implemented; "
                "requires live hardware qualification.",
            ),
            DevicePath(
                DeviceTransport.WEB_USB,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Browser Chromium WebUSB FTDI/CP2102 serial bridge implemented; "
                "requires live hardware qualification.",
            ),
        ),
    ),
    DeviceType.OPENBCI_CYTON_DAISY: DeviceInfo(
        device_type=DeviceType.OPENBCI_CYTON_DAISY,
        category=DeviceCategory.EEG,
        board_id=2,
        eeg_channels=(1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16),
        sample_rate=125,
        display_name="OpenBCI Cyton+Daisy",
        channel_map=(
            "Fp1",
            "Fp2",
            "C3",
            "C4",
            "P7",
            "P8",
            "O1",
            "O2",
            "F7",
            "F8",
            "F3",
            "F4",
            "T7",
            "T8",
            "P3",
            "P4",
        ),
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "The OpenBCI USB dongle serial port is required. Each input defaults to EEG. "
                "Assign EMG, ECG or EOG in its place for this connection.",
            ),
            DevicePath(
                DeviceTransport.WEB_SERIAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Browser Chromium Web Serial 16-channel Daisy binary driver implemented; "
                "requires live hardware qualification.",
            ),
            DevicePath(
                DeviceTransport.WEB_USB,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Browser Chromium WebUSB FTDI/CP2102 serial bridge implemented; "
                "requires live hardware qualification.",
            ),
        ),
    ),
    DeviceType.OPENBCI_GANGLION: DeviceInfo(
        device_type=DeviceType.OPENBCI_GANGLION,
        category=DeviceCategory.EEG,
        board_id=1,
        eeg_channels=(1, 2, 3, 4),
        sample_rate=200,
        display_name="OpenBCI Ganglion",
        channel_map=("Fp1", "Fp2", "O1", "O2"),
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "The Ganglion BLE dongle serial port is required. The MAC address is optional. "
                "Each input defaults to EEG. Assign EMG, ECG or EOG in its place for this "
                "connection.",
            ),
            DevicePath(
                DeviceTransport.WEB_BLUETOOTH,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Browser Chromium Web Bluetooth 0xFE84 18/19-bit delta driver implemented; "
                "requires live hardware qualification.",
            ),
        ),
    ),
    DeviceType.OPENBCI_GANGLION_NATIVE: DeviceInfo(
        device_type=DeviceType.OPENBCI_GANGLION_NATIVE,
        category=DeviceCategory.EEG,
        board_id=46,
        eeg_channels=(1, 2, 3, 4),
        sample_rate=200,
        display_name="OpenBCI Ganglion (native BLE)",
        channel_map=("Fp1", "Fp2", "O1", "O2"),
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Use firmware 3 and the computer's Bluetooth Low Energy adapter. "
                "Enter the exact BLE MAC address shown by the host. No serial dongle is used. "
                "Each of the four inputs can record EEG, EMG, ECG or EOG at 200 Hz.",
            ),
        ),
    ),
    DeviceType.NEUROPAWN_KNIGHT: _knight(DeviceType.NEUROPAWN_KNIGHT, "NeuroPawn Knight", 57, 21),
    DeviceType.NEUROPAWN_KNIGHT_IMU: _knight(
        DeviceType.NEUROPAWN_KNIGHT_IMU, "NeuroPawn Knight IMU", 66, 57
    ),
    DeviceType.MENTALAB_EXPLORE_4: _mentalab(
        DeviceType.MENTALAB_EXPLORE_4, "Mentalab Explore 4", 44, 4
    ),
    DeviceType.MENTALAB_EXPLORE_8: _mentalab(
        DeviceType.MENTALAB_EXPLORE_8, "Mentalab Explore 8", 45, 8
    ),
    DeviceType.MENTALAB_EXPLORE_PLUS_8: _mentalab(
        DeviceType.MENTALAB_EXPLORE_PLUS_8, "Mentalab Explore+ 8", 54, 8
    ),
    DeviceType.MENTALAB_EXPLORE_PLUS_32: _mentalab(
        DeviceType.MENTALAB_EXPLORE_PLUS_32, "Mentalab Explore+ 32", 55, 32
    ),
    DeviceType.MUSE_2: DeviceInfo(
        device_type=DeviceType.MUSE_2,
        category=DeviceCategory.EEG,
        board_id=38,
        eeg_channels=(1, 2, 3, 4),
        sample_rate=256,
        display_name="Muse 2",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Local installation with Bluetooth Low Energy on the host; optional MAC address.",
            ),
            DevicePath(
                DeviceTransport.WEB_BLUETOOTH,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Chromium desktop/Android Web Bluetooth (Muse 0xFE8D 256 Hz EEG, 64 Hz 24-bit PPG, "
                "and 52 Hz IMU); Safari, iOS WebKit, and Firefox require a native host.",
            ),
        ),
    ),
    DeviceType.MUSE_S: DeviceInfo(
        device_type=DeviceType.MUSE_S,
        category=DeviceCategory.EEG,
        board_id=39,
        eeg_channels=(1, 2, 3, 4),
        sample_rate=256,
        display_name="Muse S",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Local installation with Bluetooth Low Energy on the host; optional MAC address.",
            ),
            DevicePath(
                DeviceTransport.WEB_BLUETOOTH,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Chromium desktop/Android Web Bluetooth (Muse 0xFE8D 256 Hz EEG, 64 Hz 24-bit PPG, "
                "and 52 Hz IMU); Safari, iOS WebKit, and Firefox require a native host.",
            ),
        ),
    ),
    DeviceType.MUSE_S_BLED: DeviceInfo(
        device_type=DeviceType.MUSE_S_BLED,
        category=DeviceCategory.EEG,
        board_id=21,
        eeg_channels=(1, 2, 3, 4),
        channel_map=("TP9", "AF7", "AF8", "TP10"),
        sample_rate=256,
        display_name="Muse S via BLED112",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Supply the serial port of the deprecated BLED112 dongle. Keep only the "
                "intended headset discoverable. One Muse BLED connection per process. "
                "Default p21 provides four EEG channels at 256 Hz and motion at 52 Hz.",
            ),
        ),
    ),
    DeviceType.MUSE_2_BLED: DeviceInfo(
        device_type=DeviceType.MUSE_2_BLED,
        category=DeviceCategory.EEG,
        board_id=22,
        eeg_channels=(1, 2, 3, 4),
        channel_map=("TP9", "AF7", "AF8", "TP10"),
        sample_rate=256,
        display_name="Muse 2 via BLED112",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Supply the serial port of the deprecated BLED112 dongle. Keep only the "
                "intended headset discoverable. One Muse BLED connection per process. "
                "Default p21 provides four EEG channels at 256 Hz and motion at 52 Hz.",
            ),
        ),
    ),
    DeviceType.MUSE_2016: DeviceInfo(
        device_type=DeviceType.MUSE_2016,
        category=DeviceCategory.EEG,
        board_id=41,
        eeg_channels=(1, 2, 3, 4),
        channel_map=("TP9", "AF7", "AF8", "TP10"),
        sample_rate=256,
        display_name="Muse 2016",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Use local BrainFlow with Bluetooth Low Energy. "
                "Four EEG channels at 256 Hz and motion at 52 Hz. No optical pulse channel.",
            ),
        ),
    ),
    DeviceType.MUSE_2016_BLED: DeviceInfo(
        device_type=DeviceType.MUSE_2016_BLED,
        category=DeviceCategory.EEG,
        board_id=42,
        eeg_channels=(1, 2, 3, 4),
        channel_map=("TP9", "AF7", "AF8", "TP10"),
        sample_rate=256,
        display_name="Muse 2016 via BLED112",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Supply the dongle serial port for the deprecated BLED112 driver. "
                "Four EEG channels at 256 Hz and motion at 52 Hz. No optical pulse channel.",
            ),
        ),
    ),
    DeviceType.ENOPHONE: DeviceInfo(
        device_type=DeviceType.ENOPHONE,
        category=DeviceCategory.EEG,
        board_id=37,
        eeg_channels=(1, 2, 3, 4),
        channel_map=("A2", "A1", "C4", "C3"),
        sample_rate=250,
        display_name="Enophone",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Pair the headphones over Bluetooth first. Supply the Bluetooth address on "
                "Linux. Windows and macOS can discover it. Four EEG channels at 250 Hz.",
            ),
        ),
    ),
    # 2026-12-24, BrainFlow 5.24.0, board 56. The unsigned subtraction loses
    # negative polarity and wraps 0xFFFFFF (-1) to 4294967295 before scaling.
    # https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/pieeg/pieeg_board.cpp#L258-L269
    DeviceType.PIEEG: DeviceInfo(
        device_type=DeviceType.PIEEG,
        category=DeviceCategory.EEG,
        board_id=56,
        eeg_channels=(1, 2, 3, 4, 5, 6, 7, 8),
        sample_rate=250,
        display_name="PiEEG",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.NOT_INTEGRATED,
                "BrainFlow 5.24.0 loses EEG polarity. Recording and playback require a "
                "verified driver that preserves signed voltages on Raspberry Pi.",
            ),
        ),
    ),
    **{
        device: _ant_neuro(device, model, board_id, eeg_count, rate)
        for device, model, board_id, eeg_count, rate in (
            (DeviceType.ANT_NEURO_EE_410, "410", 24, 0, 2000),
            (DeviceType.ANT_NEURO_EE_411, "411", 25, 8, 2000),
            (DeviceType.ANT_NEURO_EE_430, "430", 26, 8, 512),
            (DeviceType.ANT_NEURO_EE_211, "211", 27, 64, 2000),
            (DeviceType.ANT_NEURO_EE_212, "212", 28, 32, 2000),
            (DeviceType.ANT_NEURO_EE_213, "213", 29, 16, 2000),
            (DeviceType.ANT_NEURO_EE_214, "214", 30, 32, 2000),
            (DeviceType.ANT_NEURO_EE_215, "215", 31, 64, 2000),
            (DeviceType.ANT_NEURO_EE_221, "221", 32, 16, 16000),
            (DeviceType.ANT_NEURO_EE_222, "222", 33, 32, 16000),
            (DeviceType.ANT_NEURO_EE_223, "223", 34, 32, 16000),
            (DeviceType.ANT_NEURO_EE_224, "224", 35, 64, 16000),
            (DeviceType.ANT_NEURO_EE_225, "225", 36, 64, 16000),
            (DeviceType.ANT_NEURO_EE_511, "511", 51, 24, 4096),
        )
    },
    DeviceType.NEUROSITY_CROWN: DeviceInfo(
        device_type=DeviceType.NEUROSITY_CROWN,
        category=DeviceCategory.EEG,
        board_id=23,
        eeg_channels=(1, 2, 3, 4, 5, 6, 7, 8),
        sample_rate=256,
        display_name="Neurosity Crown",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Local installation on the same network as the Crown, which broadcasts its stream.",
            ),
            DevicePath(
                DeviceTransport.VENDOR_SDK,
                IntegrationStatus.NOT_INTEGRATED,
                "The Neurosity SDK and account sign-in are not integrated.",
            ),
        ),
    ),
    DeviceType.UNICORN_HYBRID_BLACK: DeviceInfo(
        device_type=DeviceType.UNICORN_HYBRID_BLACK,
        category=DeviceCategory.EEG,
        board_id=8,
        eeg_channels=(0, 1, 2, 3, 4, 5, 6, 7),
        sample_rate=250,
        display_name="g.tec Unicorn Hybrid Black",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Local installation with the headset paired over Bluetooth; BrainFlow opens the "
                "first paired Unicorn through g.tec's library and streams 8-channel EEG, "
                "accelerometer, gyroscope and battery.",
            ),
        ),
    ),
    DeviceType.BRAINBIT: DeviceInfo(
        device_type=DeviceType.BRAINBIT,
        category=DeviceCategory.EEG,
        board_id=7,
        eeg_channels=(1, 2, 3, 4),
        sample_rate=250,
        channel_map=("T3", "T4", "O1", "O2"),
        display_name="BrainBit",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Local BrainFlow on Windows or macOS. Use one discoverable headset. "
                "Four EEG channels at 250 Hz. Electrode resistance and battery rows "
                "hold the last reported values.",
            ),
        ),
    ),
    DeviceType.BRAINBIT_BLED: DeviceInfo(
        device_type=DeviceType.BRAINBIT_BLED,
        category=DeviceCategory.EEG,
        board_id=18,
        eeg_channels=(1, 2, 3, 4),
        sample_rate=250,
        channel_map=("T3", "T4", "O1", "O2"),
        display_name="BrainBit via BLED112",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Legacy BrainFlow driver. Supply the serial port of the BLED112 dongle. "
                "Four EEG channels at 250 Hz. The battery row has no verified unit. "
                "BrainFlow has deprecated this transport.",
            ),
        ),
    ),
    DeviceType.CALLIBRI_EEG: DeviceInfo(
        device_type=DeviceType.CALLIBRI_EEG,
        category=DeviceCategory.EEG,
        board_id=9,
        eeg_channels=(1,),
        sample_rate=250,
        display_name="Callibri Yellow (EEG)",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Local BrainFlow on Windows 10 or later or macOS. One EEG channel at 250 Hz "
                "using the standard electrodes. Select one Callibri mode at a time.",
            ),
        ),
    ),
    DeviceType.CALLIBRI_EMG: DeviceInfo(
        device_type=DeviceType.CALLIBRI_EMG,
        category=DeviceCategory.BIOFEEDBACK,
        board_id=10,
        eeg_channels=(),
        sample_rate=1000,
        display_name="Callibri Yellow (EMG)",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Local BrainFlow on Windows 10 or later or macOS. One EMG channel at 1000 Hz "
                "using the standard electrodes. Select one Callibri mode at a time.",
            ),
        ),
    ),
    DeviceType.CALLIBRI_ECG: DeviceInfo(
        device_type=DeviceType.CALLIBRI_ECG,
        category=DeviceCategory.BIOFEEDBACK,
        board_id=11,
        eeg_channels=(),
        sample_rate=125,
        display_name="Callibri Yellow (ECG)",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Local BrainFlow on Windows 10 or later or macOS. One ECG channel at 125 Hz "
                "using the standard electrodes. Select one Callibri mode at a time.",
            ),
        ),
    ),
    DeviceType.FREEEEG32: DeviceInfo(
        device_type=DeviceType.FREEEEG32,
        category=DeviceCategory.EEG,
        board_id=17,
        eeg_channels=tuple(range(1, 33)),
        sample_rate=512,
        display_name="FreeEEG32",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Use the local serial port. 32 shared inputs at 512 Hz. Each input defaults "
                "to EEG and may be assigned to EMG or ECG for this connection.",
            ),
        ),
    ),
    DeviceType.FREEEEG128: DeviceInfo(
        device_type=DeviceType.FREEEEG128,
        category=DeviceCategory.EEG,
        board_id=52,
        eeg_channels=tuple(range(1, 129)),
        sample_rate=256,
        display_name="FreeEEG128",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Use the local serial port. 128 shared inputs at 256 Hz. Each input defaults "
                "to EEG and may be assigned to EMG or ECG for this connection.",
            ),
        ),
    ),
    DeviceType.IRONBCI_32: DeviceInfo(
        device_type=DeviceType.IRONBCI_32,
        category=DeviceCategory.EEG,
        board_id=65,
        eeg_channels=tuple(range(1, 33)),
        sample_rate=512,
        display_name="IronBCI32",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Use the local serial port. 32 shared inputs at 512 Hz. Each input defaults "
                "to EEG and may be assigned to EMG or ECG for this connection.",
            ),
        ),
    ),
    DeviceType.SYNTHETIC_HR: DeviceInfo(
        device_type=DeviceType.SYNTHETIC_HR,
        category=DeviceCategory.HR,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Synthetic Heart Rate",
        paths=(
            DevicePath(
                DeviceTransport.SYNTHETIC,
                IntegrationStatus.SIMULATED,
                "Generated in the server process for testing; not a physical signal.",
            ),
        ),
    ),
    DeviceType.OURA_RING: DeviceInfo(
        device_type=DeviceType.OURA_RING,
        category=DeviceCategory.WEARABLE,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Oura Ring",
        paths=(
            DevicePath(
                DeviceTransport.CLOUD_OAUTH,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Import saved readings in the built-in web app under Settings → Integrations → "
                "Oura with Oura OAuth consent. No live device stream. "
                "Operator setup: " + provider_requirement("oura"),
            ),
        ),
    ),
    DeviceType.WHOOP_BAND: DeviceInfo(
        device_type=DeviceType.WHOOP_BAND,
        category=DeviceCategory.WEARABLE,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="WHOOP Band",
        paths=(
            DevicePath(
                DeviceTransport.CLOUD_OAUTH,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Import saved readings in the built-in web app under Settings → Integrations → "
                "WHOOP with WHOOP OAuth consent. No live device stream. "
                "Operator setup: " + provider_requirement("whoop"),
            ),
        ),
    ),
    DeviceType.GENERIC_BLE_HR: DeviceInfo(
        device_type=DeviceType.GENERIC_BLE_HR,
        category=DeviceCategory.WEARABLE,
        board_id=-1,
        eeg_channels=(),
        sample_rate=1,
        display_name="Generic BLE Heart Rate",
        paths=(
            DevicePath(
                DeviceTransport.WEB_BLUETOOTH,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Chromium desktop/Android Web Bluetooth (Bluetooth SIG 0x180D Heart Rate & RR); "
                "Safari, iOS WebKit, and Firefox require a native host.",
            ),
        ),
    ),
    DeviceType.GENERIC_BLE_PLX: DeviceInfo(
        device_type=DeviceType.GENERIC_BLE_PLX,
        category=DeviceCategory.BIOFEEDBACK,
        board_id=-1,
        eeg_channels=(),
        sample_rate=1,
        display_name="Generic BLE Pulse Oximeter (0x1822)",
        paths=(
            DevicePath(
                DeviceTransport.WEB_BLUETOOTH,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Chromium desktop/Android Web Bluetooth (Bluetooth SIG 0x1822 PLX Spot-Check "
                "0x2A5E and Continuous 0x2A5F IEEE-11073 SFLOAT SpO2, pulse rate, PAI, plus "
                "0x180F Battery and 0x180A Device Info; hardware timing qualification open); "
                "Safari, iOS WebKit, and Firefox require a native host.",
            ),
        ),
    ),
    DeviceType.GENERIC_BLE_THERMOMETER: DeviceInfo(
        device_type=DeviceType.GENERIC_BLE_THERMOMETER,
        category=DeviceCategory.BIOFEEDBACK,
        board_id=-1,
        eeg_channels=(),
        sample_rate=1,
        display_name="Generic BLE Health Thermometer (0x1809)",
        paths=(
            DevicePath(
                DeviceTransport.WEB_BLUETOOTH,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Chromium desktop/Android Web Bluetooth (Bluetooth SIG 0x1809 Health Thermometer "
                "0x2A1C / 0x2A1E IEEE-11073 FLOAT Celsius/Fahrenheit temperature plus 0x180F "
                "Battery and 0x180A Device Info; hardware timing qualification open); Safari, "
                "iOS WebKit, and Firefox require a native host.",
            ),
        ),
    ),
    DeviceType.EMOTIV_EPOC_X: DeviceInfo(
        device_type=DeviceType.EMOTIV_EPOC_X,
        category=DeviceCategory.EEG,
        board_id=-1,
        eeg_channels=tuple(range(14)),
        sample_rate=256,
        display_name="Emotiv EPOC X",
        paths=(
            DevicePath(
                DeviceTransport.EMOTIV_CORTEX_LOCAL,
                IntegrationStatus.NOT_INTEGRATED,
                "Needs the Emotiv Cortex app on the user's computer and an Emotiv client ID "
                "and licence.",
            ),
        ),
    ),
    DeviceType.EMOTIV_INSIGHT: DeviceInfo(
        device_type=DeviceType.EMOTIV_INSIGHT,
        category=DeviceCategory.EEG,
        board_id=-1,
        eeg_channels=(0, 1, 2, 3, 4),
        sample_rate=128,
        display_name="Emotiv Insight",
        paths=(
            DevicePath(
                DeviceTransport.EMOTIV_CORTEX_LOCAL,
                IntegrationStatus.NOT_INTEGRATED,
                "Needs the Emotiv Cortex app on the user's computer and an Emotiv client ID "
                "and licence.",
            ),
        ),
    ),
    DeviceType.FOCUSCALM: DeviceInfo(
        device_type=DeviceType.FOCUSCALM,
        category=DeviceCategory.EEG,
        board_id=-1,
        eeg_channels=(0, 1),
        sample_rate=512,
        display_name="FocusCalm",
        paths=(
            DevicePath(
                DeviceTransport.NONE,
                IntegrationStatus.NOT_INTEGRATED,
                "No published device protocol and no BrainFlow board were found.",
            ),
        ),
    ),
    DeviceType.MENDI_FNIRS: DeviceInfo(
        device_type=DeviceType.MENDI_FNIRS,
        category=DeviceCategory.FNIRS,
        board_id=-1,
        eeg_channels=(),
        sample_rate=10,
        display_name="Mendi fNIRS",
        paths=(
            DevicePath(
                DeviceTransport.WEB_BLUETOOTH,
                IntegrationStatus.NOT_INTEGRATED,
                "The vendor's Bluetooth protocol is not published.",
            ),
        ),
    ),
    DeviceType.LSL_STREAM: DeviceInfo(
        device_type=DeviceType.LSL_STREAM,
        category=DeviceCategory.EEG,
        board_id=-1,
        eeg_channels=(0,),
        sample_rate=256,
        display_name="Lab Streaming Layer (LSL) Stream",
        paths=(
            DevicePath(
                DeviceTransport.LSL_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Local installation on the same LAN as an LSL outlet (EEG, Muse, OpenBCI, "
                "Neurable or research rig); pass stream type and optional stream name.",
            ),
        ),
    ),
    DeviceType.POLAR_H10: DeviceInfo(
        device_type=DeviceType.POLAR_H10,
        category=DeviceCategory.HR,
        board_id=-1,
        eeg_channels=(),
        sample_rate=130,
        display_name="Polar H10",
        paths=(
            DevicePath(
                DeviceTransport.WEB_BLUETOOTH,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Chromium desktop/Android Web Bluetooth (Polar H10 PMD 130 Hz signed 24-bit ECG "
                "with control-point acknowledgement, 25/50/100/200 Hz 3-axis accelerometer, "
                "Pan-Tompkins host-timed RR extraction, and causal 4 Hz ECG-derived respiration "
                "surrogate [Moody et al. 1985; not validated against a respiration reference]; "
                "hardware timing qualification open); "
                "Safari, iOS WebKit, and Firefox require a native host.",
            ),
            DevicePath(
                DeviceTransport.CLOUD_OAUTH,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Register an application in Polar Flow for AccessLink credentials. "
                "In the built-in web app, open Settings → Integrations → Polar. "
                "With consent, import saved exercises and sleep from the Polar Flow account. "
                "These records cannot drive live feedback.",
            ),
        ),
    ),
    DeviceType.POLAR_VERITY: DeviceInfo(
        device_type=DeviceType.POLAR_VERITY,
        category=DeviceCategory.HR,
        board_id=-1,
        eeg_channels=(),
        sample_rate=55,
        display_name="Polar Verity Sense",
        paths=(
            DevicePath(
                DeviceTransport.WEB_BLUETOOTH,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Chromium desktop/Android Web Bluetooth (Polar Verity Sense PMD 55/135 Hz "
                "4-channel optical PPG, optical PPI with blocker and skin-contact quality gating, "
                "and 52 Hz 3-axis accelerometer; hardware timing qualification open); "
                "Safari, iOS WebKit, and Firefox require a native host.",
            ),
            DevicePath(
                DeviceTransport.CLOUD_OAUTH,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Register an application in Polar Flow for AccessLink credentials. "
                "In the built-in web app, open Settings → Integrations → Polar. "
                "With consent, import saved exercises and sleep from the Polar Flow account. "
                "These records cannot drive live feedback.",
            ),
        ),
    ),
    DeviceType.MOVESENSE_HR2: DeviceInfo(
        device_type=DeviceType.MOVESENSE_HR2,
        category=DeviceCategory.HR,
        board_id=-1,
        eeg_channels=(),
        sample_rate=250,
        display_name="Movesense HR2",
        paths=(
            DevicePath(
                DeviceTransport.WEB_BLUETOOTH,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Chromium desktop/Android Web Bluetooth (open Movesense GATT SensorData Protocol "
                "125–500 Hz single-lead ECG, beat-to-beat HR/RR, 13–208 Hz 9-axis IMU, and "
                "temperature; hardware timing qualification open); Safari, iOS WebKit, and "
                "Firefox require a native host.",
            ),
        ),
    ),
    DeviceType.MOVESENSE_FLASH: DeviceInfo(
        device_type=DeviceType.MOVESENSE_FLASH,
        category=DeviceCategory.HR,
        board_id=-1,
        eeg_channels=(),
        sample_rate=250,
        display_name="Movesense Flash",
        paths=(
            DevicePath(
                DeviceTransport.WEB_BLUETOOTH,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Chromium desktop/Android Web Bluetooth (open Movesense GATT SensorData Protocol "
                "125–500 Hz single-lead ECG, beat-to-beat HR/RR, 13–208 Hz 9-axis IMU, and "
                "temperature on non-medical Flash firmware; Movesense MD medical firmware is not "
                "integrated; hardware timing qualification open); Safari, iOS WebKit, and "
                "Firefox require a native host.",
            ),
        ),
    ),
    DeviceType.FITBIT: DeviceInfo(
        device_type=DeviceType.FITBIT,
        category=DeviceCategory.WEARABLE,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Fitbit",
        paths=(
            DevicePath(
                DeviceTransport.CLOUD_OAUTH,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Import Fitbit readings in Settings → Integrations → Google Health "
                "with fresh Google OAuth consent. No live device stream. "
                "Operator setup: " + provider_requirement("google_health"),
            ),
        ),
    ),
    DeviceType.GARMIN: DeviceInfo(
        device_type=DeviceType.GARMIN,
        category=DeviceCategory.WEARABLE,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Garmin",
        paths=(
            DevicePath(
                DeviceTransport.CLOUD_OAUTH,
                IntegrationStatus.NOT_INTEGRATED,
                "Needs Garmin Health API partner approval for the operator.",
            ),
        ),
    ),
    DeviceType.SAMSUNG_HEALTH: DeviceInfo(
        device_type=DeviceType.SAMSUNG_HEALTH,
        category=DeviceCategory.WEARABLE,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Samsung Health",
        paths=(
            DevicePath(
                DeviceTransport.COMPANION_APP,
                IntegrationStatus.NOT_INTEGRATED,
                "Samsung Health data is available only to an approved Android app; none exists.",
            ),
        ),
    ),
    DeviceType.HUAWEI_HEALTH: DeviceInfo(
        device_type=DeviceType.HUAWEI_HEALTH,
        category=DeviceCategory.WEARABLE,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Huawei Health",
        paths=(
            DevicePath(
                DeviceTransport.CLOUD_OAUTH,
                IntegrationStatus.NOT_INTEGRATED,
                "Needs Huawei Health Kit partner approval for the operator.",
            ),
        ),
    ),
    DeviceType.APPLE_WATCH: DeviceInfo(
        device_type=DeviceType.APPLE_WATCH,
        category=DeviceCategory.WEARABLE,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Apple Watch",
        paths=(
            DevicePath(
                DeviceTransport.COMPANION_APP,
                IntegrationStatus.NOT_INTEGRATED,
                "HealthKit data needs an iOS companion app; none exists.",
            ),
        ),
    ),
    DeviceType.WITHINGS: DeviceInfo(
        device_type=DeviceType.WITHINGS,
        category=DeviceCategory.WEARABLE,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Withings",
        paths=(
            DevicePath(
                DeviceTransport.CLOUD_OAUTH,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Import saved readings in the built-in web app under Settings → Integrations → "
                "Withings with Withings OAuth consent. No live device stream. "
                "Operator setup: " + provider_requirement("withings"),
            ),
        ),
    ),
    DeviceType.EIGHTSLEEP: DeviceInfo(
        device_type=DeviceType.EIGHTSLEEP,
        category=DeviceCategory.WEARABLE,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Eight Sleep",
        paths=(
            DevicePath(
                DeviceTransport.NONE,
                IntegrationStatus.NOT_INTEGRATED,
                "No public Eight Sleep API was found.",
            ),
        ),
    ),
    DeviceType.TERRA_UNIFIED: DeviceInfo(
        device_type=DeviceType.TERRA_UNIFIED,
        category=DeviceCategory.WEARABLE,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Terra (Unified API)",
        paths=(
            DevicePath(
                DeviceTransport.CLOUD_OAUTH,
                IntegrationStatus.NOT_INTEGRATED,
                "Needs a paid Terra plan and API key held by the operator.",
            ),
        ),
    ),
    # 2026-12-24: both Windows drivers return ADC counts instead of microvolts.
    # https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/docs/SupportedBoards.rst#L644-L691
    DeviceType.GFORCE_PRO: DeviceInfo(
        device_type=DeviceType.GFORCE_PRO,
        category=DeviceCategory.BIOFEEDBACK,
        board_id=16,
        eeg_channels=(),
        sample_rate=500,
        display_name="OYMotion gForcePro",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.NOT_INTEGRATED,
                "The Windows driver supplies raw EMG counts. Recording and playback "
                "require verified channel mapping and calibration to microvolts.",
            ),
        ),
    ),
    # BrainFlow 5.24.0 requests 32 bytes but iterates 32 // 12 times.
    # https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/third_party/gForceSDKCXX/src/inc/gforce_handle.h#L49-L54
    DeviceType.GFORCE_DUAL: DeviceInfo(
        device_type=DeviceType.GFORCE_DUAL,
        category=DeviceCategory.BIOFEEDBACK,
        board_id=19,
        eeg_channels=(),
        sample_rate=500,
        display_name="OYMotion gForceDual",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.NOT_INTEGRATED,
                "The Windows driver supplies raw EMG counts. Recording and playback "
                "require verified channel mapping and calibration to microvolts. "
                "The BrainFlow 5.24.0 source reads only two of eight sample pairs "
                "from a full 32-byte payload.",
            ),
        ),
    ),
    DeviceType.EMOTIBIT: DeviceInfo(
        device_type=DeviceType.EMOTIBIT,
        category=DeviceCategory.BIOFEEDBACK,
        board_id=47,
        eeg_channels=(),
        sample_rate=25,
        display_name="EmotiBit",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.NOT_INTEGRATED,
                "The BrainFlow 5.24.0 driver does not limit the size of an EmotiBit packet. "
                "Connections are disabled until a fixed release is available and pinned.",
            ),
        ),
    ),
    DeviceType.SHIMMER3_GSR_PLUS: DeviceInfo(
        device_type=DeviceType.SHIMMER3_GSR_PLUS,
        category=DeviceCategory.BIOFEEDBACK,
        board_id=68,
        eeg_channels=(),
        sample_rate=512,
        display_name="Shimmer3 GSR+",
        paths=(
            DevicePath(
                DeviceTransport.BRAINFLOW_LOCAL,
                IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED,
                "Local installation with the unit's Bluetooth serial port; streams EDA in "
                "microsiemens via BrainFlow. Its motion, temperature, ECG and battery rows are "
                "raw counts and are not streamed. Only the original Shimmer3 (hardware version "
                "3) opens; BrainFlow refuses the Shimmer3R.",
            ),
        ),
    ),
    DeviceType.HEARTMATH: DeviceInfo(
        device_type=DeviceType.HEARTMATH,
        category=DeviceCategory.BIOFEEDBACK,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="HeartMath",
        paths=(
            DevicePath(
                DeviceTransport.WEB_BLUETOOTH,
                IntegrationStatus.NOT_INTEGRATED,
                "The sensor's Bluetooth profile has not been verified.",
            ),
        ),
    ),
    DeviceType.SPIRE: DeviceInfo(
        device_type=DeviceType.SPIRE,
        category=DeviceCategory.BIOFEEDBACK,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Spire",
        paths=(
            DevicePath(
                DeviceTransport.NONE,
                IntegrationStatus.NOT_INTEGRATED,
                "No published device protocol was found.",
            ),
        ),
    ),
    DeviceType.LIEF: DeviceInfo(
        device_type=DeviceType.LIEF,
        category=DeviceCategory.BIOFEEDBACK,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Lief",
        paths=(
            DevicePath(
                DeviceTransport.NONE,
                IntegrationStatus.NOT_INTEGRATED,
                "No published device protocol was found.",
            ),
        ),
    ),
    DeviceType.APOLLO_NEURO: DeviceInfo(
        device_type=DeviceType.APOLLO_NEURO,
        category=DeviceCategory.HAPTIC,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Apollo Neuro",
        paths=(
            DevicePath(
                DeviceTransport.NONE,
                IntegrationStatus.NOT_INTEGRATED,
                "No published device protocol was found.",
            ),
        ),
    ),
    DeviceType.DEXCOM: DeviceInfo(
        device_type=DeviceType.DEXCOM,
        category=DeviceCategory.METABOLIC,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="Dexcom CGM",
        paths=(
            DevicePath(
                DeviceTransport.CLOUD_OAUTH,
                IntegrationStatus.NOT_INTEGRATED,
                "Needs a Dexcom developer application registered by the operator.",
            ),
        ),
    ),
    DeviceType.FREESTYLE_LIBRE: DeviceInfo(
        device_type=DeviceType.FREESTYLE_LIBRE,
        category=DeviceCategory.METABOLIC,
        board_id=-1,
        eeg_channels=(),
        sample_rate=0,
        display_name="FreeStyle Libre",
        paths=(
            DevicePath(
                DeviceTransport.NONE,
                IntegrationStatus.NOT_INTEGRATED,
                "No official public FreeStyle Libre data API was found.",
            ),
        ),
    ),
    **{model.device: _synchroni(board, model) for board, model in SYNCHRONI_RECORDINGS.items()},
}
