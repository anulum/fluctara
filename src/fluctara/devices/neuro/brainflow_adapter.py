# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Brainflow Adapter
"""BrainFlow SDK wrapper with multi-modal descriptors, adaptive polling and hardware timestamps.

A device is opened only on a user-local runtime (never on the hosted production service) and
only when the catalogue records a local BrainFlow path for it. Without that guard a device
whose catalogue entry carries no board — ``board_id`` ``-1`` — would open BrainFlow's
synthetic board and stream generated samples under that device's name.

Multi-modal boards expose EEG, PPG, EDA, skin temperature, accelerometer, gyroscope and
marker channels across one or more BrainFlow presets, together with BrainFlow's
``timestamp_channel``. Each emitted canonical :class:`~fluctara.contracts.frames.SignalFrame`
retains host-monotonic receipt time alongside hardware ``source_timestamp_ns`` and measured
``clock_drift_ns`` extensions.

A transport failure while streaming (a USB or radio drop, or a board session released
underneath the adapter) ends the stream instead of leaving it frozen: the adapter marks
itself disconnected, records the reason and reports the loss once, so a closed loop never
keeps running on the last samples it received.

Electrode impedance and battery rows mean different things on different boards, so each
streams only where a primary source (the board's driver or firmware) states its unit; any
other such row is refused and listed on the layout. Where the driver writes a placeholder
before the device first reports (``0``), every frame marks those samples ``not_reported`` at
``warning`` severity: the mark is scoped to its channel, while the acquisition monitor reads
any ``invalid`` mark as making the whole frame untrusted, which would hold the board's measured
channels (EEG beside Ganglion's impedance rows) and latch the closed loop off.

A recording of a catalogued board can be replayed through BrainFlow's playback board
(:class:`BrainFlowPlayback`). The replay uses the recorded board's own descriptor, and every
frame it delivers is marked simulated, so a recording is never taken for live device data.
"""

from __future__ import annotations

import contextlib
import importlib.metadata
import logging
import math
import threading
import time
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, NamedTuple
from uuid import uuid4

from fluctara.config import local_hardware_transports_enabled
from fluctara.contracts.frames import QualityAnnotation, QualitySeverity, SignalFrame
from fluctara.devices.catalog import (
    DEVICE_CATALOG,
    SYNCHRONI_RECORDINGS,
    SYNTHETIC_BOARD_ID,
    DeviceInfo,
)
from fluctara.devices.errors import (
    STREAM_LOST_TRANSPORT_ERROR,
    BrainFlowVersionUnauditedError,
    DeviceHasNoStreamError,
    DeviceNotIntegratedError,
    LocalHardwareRuntimeRequiredError,
)
from fluctara.devices.exg_montage import (
    EXG_DESCRIPTOR_KEYS,
    BrainFlowExgMontage,
    ExgModality,
    apply_brainflow_exg_montage,
)
from fluctara.devices.extras import INSTALL_DEVICE_PACKAGES
from fluctara.devices.frames import SignalChannel, SignalFrameFactory
from fluctara.devices.neuro.brainflow_athena import (
    ATHENA,
    ATHENA_EEG_ROWS,
    ATHENA_ROWS,
    ATHENA_SITES,
    athena_quality,
    matches_athena,
)
from fluctara.devices.neuro.brainflow_biolistener import AUXILIARY_ROWS as BIOLISTENER_AUXILIARY
from fluctara.devices.neuro.brainflow_biolistener import (
    BIOLISTENER,
    matches_biolistener,
)
from fluctara.devices.neuro.brainflow_biolistener import IMU_SOURCE as BIOLISTENER_IMU
from fluctara.devices.neuro.brainflow_explore import (
    EXPLORE_BOARDS,
    EXPLORE_MODALITIES,
    EXPLORE_SOURCES,
)
from fluctara.devices.neuro.brainflow_identity import PINNED_HARDWARE_IDS as PINNED_HARDWARE_IDS
from fluctara.devices.neuro.brainflow_identity import matches_identity
from fluctara.devices.neuro.brainflow_knight import (
    KNIGHT_AXES,
    KNIGHT_BOARDS,
    KNIGHT_IMU,
    enable_knight_inputs,
    knight_motion_quality,
    knight_motion_rows,
)
from fluctara.devices.neuro.brainflow_neurosity import (
    CROWN,
    CROWN_SITES,
    NOTION_SITES,
    OSC_ROWS,
    matches_crown,
)
from fluctara.devices.neuro.brainflow_playback_markers import PlaybackMarkers
from fluctara.devices.neuro.brainflow_recordings import (
    AAVAA_V3,
    GALEA,
    GALEA_AUXILIARY,
    RECORDING_BOARDS,
    RecordedBoard,
    matches_aavaa,
    matches_galea,
)
from fluctara.devices.neuro.brainflow_synchroni import matches_recording, recording_quality
from fluctara.devices.neuro.brainflow_transport import validate_live_selector
from fluctara.devices.neuro.brainflow_wifi_recordings import (
    CYTON_WIFI,
    DAISY_WIFI,
    NTL_WIFI,
    SHIELD_RECORDINGS,
    matches_shield_recording,
    shield_recording_quality,
)
from fluctara.refusals import RequestRefusal

if TYPE_CHECKING:
    import brainflow.board_shim as board_shim
    from brainflow.board_shim import BoardIds, BoardShim, BrainFlowError, BrainFlowInputParams
else:
    try:
        import brainflow.board_shim as board_shim
        from brainflow.board_shim import BoardIds, BoardShim, BrainFlowError, BrainFlowInputParams
    except ImportError:
        board_shim = None
        BoardIds = None
        BoardShim = None
        BrainFlowError = None
        BrainFlowInputParams = None

HAS_BRAINFLOW = board_shim is not None

logger = logging.getLogger(__name__)

#: Errors a board's transport raises while streaming; each ends the stream as lost.
_TRANSPORT_ERRORS: tuple[type[Exception], ...] = (
    (BrainFlowError, OSError) if HAS_BRAINFLOW else (OSError,)
)

#: Connection failures whose driver diagnostics must stay out of client responses.
DEVICE_CONNECT_ERRORS: tuple[type[Exception], ...] = (
    (RuntimeError, BrainFlowError) if HAS_BRAINFLOW else (RuntimeError,)
)

#: Minimum permitted adaptive poll interval (4 ms) to bound CPU wakeups.
MIN_POLL_INTERVAL_S = 0.004
#: Maximum permitted poll interval (250 ms).
MAX_POLL_INTERVAL_S = 0.250
#: Sample-rate threshold at or above which the low-latency poll interval applies.
HIGH_RATE_THRESHOLD_HZ = 250.0
#: Default adaptive poll interval (6 ms, inside 4–8 ms) when ``sampling_rate >= 250 Hz``.
HIGH_RATE_DEFAULT_POLL_S = 0.006
#: Default poll interval when no positive sample rate is declared.
FALLBACK_POLL_INTERVAL_S = 0.050

_MARKER_MODALITY = ("marker_channel", "marker", "event.marker", "1")


#: BrainFlow board-descriptor keys mapped to canonical channel metadata, in precedence order.
#:
#: BrainFlow lists one physical row under several ExG keys when the electrode's use depends on
#: where it is placed: Cyton, Explore, FreeEEG and the synthetic board list every ExG row as
#: EEG, EMG, ECG and EOG at once. Such a row is read as the first key that names it, EEG. A
#: row only one key lists keeps that key's modality (Galea's EMG and EOG rows, Callibri's ECG
#: rows). "For EXG channels BrainFlow returns uV wherever possible" (BrainFlow 5.24.0, tag
#: commit 915009af, docs/DataFormatDesc.rst:9).
_EEG_MODALITY = ("eeg_channels", "eeg", "eeg.potential", "uV")
_BRAINFLOW_MODALITIES: tuple[tuple[str, str, str, str], ...] = (
    _EEG_MODALITY,
    ("emg_channels", "emg", "emg.potential", "uV"),
    ("ecg_channels", "ecg", "ecg.potential", "uV"),
    ("eog_channels", "eog", "eog.potential", "uV"),
    ("ppg_channels", "ppg", "ppg.optical", "1"),
    ("eda_channels", "eda", "eda.conductance", "uS"),
    ("temperature_channels", "temperature", "skin.temperature", "Cel"),
    ("accel_channels", "accel", "imu.acceleration", "g"),
    ("gyro_channels", "gyro", "imu.angular_velocity", "deg/s"),
    _MARKER_MODALITY,
)

#: Refusal reason for an impedance or battery row whose unit no primary source states.
UNIT_NOT_CITED = "unit_not_cited"

#: Quality code for samples that hold the driver's placeholder, not a measurement.
NOT_REPORTED = "not_reported"

#: Descriptor keys whose unit and meaning differ by board; each streams only with a cited unit.
_BOARD_SPECIFIC_KEYS: tuple[str, ...] = ("resistance_channels", "battery_channel")


#: Refusal reason for a catalogued board's row whose stored unit no audited source proves.
RAW_COUNTS_UNCALIBRATED = "raw_counts_uncalibrated"

#: The BrainFlow release the catalogued boards' units were audited against. A different
#: installed BrainFlow fails ``test_the_unit_audit_is_pinned_to_the_installed_brainflow``
#: on purpose: a driver can change its scaling, so the table is re-audited first.
AUDITED_BRAINFLOW_VERSION = "5.24.0"
AUDITED_BRAINFLOW_COMMIT = "915009afb0a0ea41095dc9cf90e28a99bef8c38f"

#: Refusal reason when the installed BrainFlow is not :data:`AUDITED_BRAINFLOW_VERSION`.
BRAINFLOW_VERSION_UNAUDITED = BrainFlowVersionUnauditedError.reason


def read_installed_brainflow_version() -> str | None:
    """Read the BrainFlow release from package metadata, or return ``None`` if unavailable."""
    try:
        return importlib.metadata.version("brainflow")
    except importlib.metadata.PackageNotFoundError:
        return None


#: The installed BrainFlow's version, read once when this module is imported. The checks
#: below take it as the default of an explicit ``installed_version`` argument.
INSTALLED_BRAINFLOW_VERSION: str | None = read_installed_brainflow_version()


#: Citation kind: the conversion is read in library or firmware code at a fixed commit.
LIBRARY_CODE = "library code"
#: Citation kind: the unit rests on the vendor's published statement, quoted with its URL.
VENDOR_STATEMENT = "vendor statement"


@dataclass(frozen=True)
class SourcedRowUnit:
    """The cited unit of one board's impedance or battery rows.

    Attributes
    ----------
    modality : str
        Modality tag the rows stream under (``"impedance"`` or ``"battery"``).
    measure_id : str
        Canonical measure identifier of the rows.
    unit_ucum : str
        UCUM unit the primary source states.
    not_reported : float | None
        Value the driver writes before the device first reports, or ``None`` if every
        sample is a reading.
    source : str
        The primary sources, as file and lines, for the unit and the starting value.
    kind : str
        :data:`LIBRARY_CODE` or :data:`VENDOR_STATEMENT`.
    claim : str | None
        The vendor's words for a :data:`VENDOR_STATEMENT`, verbatim and under 15 words.
    """

    modality: str
    measure_id: str
    unit_ucum: str
    not_reported: float | None
    source: str
    kind: str = LIBRARY_CODE
    claim: str | None = None


_GANGLION_FIRMWARE = (
    "OpenBCI_Ganglion_Library b6058e62 (firmware 3.0.2): OpenBCI_Ganglion_Library.cpp:440-441 "
    "divides the measured ohms by 1000 and applies the kilohm correction of :496-506, and "
    ":446-460 sends the result as a whole number"
)


def _ganglion_impedance(driver: str) -> SourcedRowUnit:
    """Describe Ganglion electrode impedance in kilohms with firmware and driver provenance."""
    return SourcedRowUnit(
        "impedance", "electrode.impedance", "kOhm", 0.0, f"{_GANGLION_FIRMWARE}; {driver}"
    )


def _battery_percent(source: str) -> SourcedRowUnit:
    """Describe the battery charge row as a percentage and retain its source."""
    return SourcedRowUnit("battery", "device.battery_charge", "%", 0.0, source)


#: g.tec's channel list for the Unicorn Hybrid Black, at a fixed commit of its own repository.
_UNICORN_README = (
    "https://github.com/unicorn-bi/Unicorn-Recorder-Hybrid-Black/blob/"
    "476f06b1bc4e15488962169e4d1863bfee9f1faa/README.md (retrieved 2026-12-05)"
)

#: Impedance and battery rows with a cited unit, keyed by BrainFlow board id and descriptor key.
SOURCED_ROW_UNITS: Mapping[tuple[int, str], SourcedRowUnit] = MappingProxyType(
    {
        # GANGLION_BOARD
        (1, "resistance_channels"): _ganglion_impedance(
            "BrainFlow 5.24.0 (915009af) openbci/ganglion.cpp:256-260 starts the rows at 0.0, "
            ":350-358 fills them"
        ),
        # GANGLION_WIFI_BOARD
        (4, "resistance_channels"): _ganglion_impedance(
            "BrainFlow 5.24.0 (915009af) openbci/ganglion_wifi.cpp:240-243 starts the rows at "
            "0.0, :300 fills them"
        ),
        # BrainBit caches each reading until its next notification.
        (7, "resistance_channels"): SourcedRowUnit(
            "impedance",
            "electrode.impedance",
            "Ohm",
            0.0,
            "https://sdk.brainbit.com/class-description-channeltype/ (retrieved 2026-12-24), "
            "Resistance. BrainFlow 5.24.0 (915009af) neuromd/brainbit.cpp:45-48, 419-422, "
            "470-501 copies the last reading for T3, T4, O1 and O2.",
            kind=VENDOR_STATEMENT,
            claim="Electrode resistance. Unit of measurement: Ohm.",
        ),
        (7, "battery_channel"): SourcedRowUnit(
            "battery",
            "device.battery_charge",
            "%",
            -1.0,
            "https://sdk.brainbit.com/class-description-batterychannel/ (retrieved 2026-12-24), "
            "BatteryChannel. BrainFlow 5.24.0 (915009af) neuromd/brainbit.cpp:44, 423, "
            "461-469 stores the last notification unchanged.",
            kind=VENDOR_STATEMENT,
            claim="battery level in the range from 0 to 100%",
        ),
        # UNICORN_BOARD: the value g.tec's library reports in every scan, not a placeholder.
        (8, "battery_channel"): SourcedRowUnit(
            "battery",
            "device.battery_charge",
            "%",
            None,
            f"{_UNICORN_README}, line 120; BrainFlow 5.24.0 (915009af) "
            "gtec/unicorn_board.cpp:198-199 copies it unscaled",
            kind=VENDOR_STATEMENT,
            claim="Battery Level in percent",
        ),
        **{
            (board, "battery_channel"): SourcedRowUnit(
                "battery",
                "device.battery_charge",
                "%",
                None,
                "BrainFlow 5.24.0 (915009af) mentalab/explore.cpp:483-516 "
                "converts voltage to an estimated percentage on each environment packet",
            )
            for board in EXPLORE_BOARDS
        },
        # GANGLION_NATIVE_BOARD
        (46, "resistance_channels"): _ganglion_impedance(
            "BrainFlow 5.24.0 (915009af) openbci/inc/ganglion_native.h:30-34 starts the rows at "
            "0.0, openbci/ganglion_native.cpp:587-596 fills them"
        ),
        # EMOTIBIT_BOARD
        (47, "battery_channel"): _battery_percent(
            "BrainFlow 5.24.0 (915009af) emotibit/emotibit.cpp:364-366 fills the row from the "
            "battery-percent tag B% (emotibit/inc/emotibit_defines.h:24); :210-213 starts it at 0.0"
        ),
        (BIOLISTENER, "battery_channel"): SourcedRowUnit(
            "battery",
            "device.battery_voltage",
            "V",
            999.0,
            f"{BIOLISTENER_IMU} src/main.cpp:30,192 initialises and scales the battery voltage.",
        ),
        (ATHENA, "battery_channel"): _battery_percent(
            "BrainFlow 5.24.0 (915009af) muse/muse_athena.cpp:752-754 scales the battery by "
            "MUSE_ATHENA_BATTERY_PERCENT_SCALE_FACTOR (muse/inc/muse_athena_constants.h:17); "
            ":162 and :408 start it at 0.0"
        ),
    }
)


@dataclass(frozen=True)
class UnitCitation:
    """The audited proof of the unit one catalogued board stores in one row.

    Attributes
    ----------
    unit_ucum : str
        The unit stored by the audited driver for this row.
    kind : str
        :data:`LIBRARY_CODE` or :data:`VENDOR_STATEMENT`.
    source : str
        Repository, commit and file:line, or the vendor document's URL.
    claim : str | None
        The vendor's words for a :data:`VENDOR_STATEMENT`: only the cells needed, verbatim and
        under 15 words, joined by ``" | "``.
    not_reported : float | None
        A value the driver writes when it has no reading, marked ``not_reported`` on the
        frame; ``None`` if every sample is a reading.
    """

    unit_ucum: str
    kind: str
    source: str
    claim: str | None = None
    not_reported: float | None = None


_BF = (
    f"BrainFlow {AUDITED_BRAINFLOW_VERSION} ({AUDITED_BRAINFLOW_COMMIT[:8]}) src/board_controller/"
)
_EBFW = "EmotiBit_FeatherWing (2b5eeae4f107e679df6b3986f031b2edf02a381b) "
_CALLIBRI_SIGNAL = UnitCitation(
    "uV",
    LIBRARY_CODE,
    f"{_BF}neuromd/callibri.cpp:231-246 (signal times 1e6 into row 1), "
    "brainflow_boards.cpp:295-324 (one of EEG, EMG or ECG). "
    "https://github.com/BrainbitLLC/neurosdk2-cpp#signal-callibri-kolibri "
    "(retrieved 2026-12-24), Receiving signal, values in volts.",
)
_MARKER = UnitCitation(
    "1", LIBRARY_CODE, f"{_BF}board.cpp:170-178, :201 (the caller's insert_marker value)"
)
_KNIGHT_EEG = UnitCitation(
    "uV",
    LIBRARY_CODE,
    f"{_BF}neuropawn/inc/knight_base.h:42-43, knight.cpp:79-84 and knight_imu.cpp:89-94 "
    "(signed counts * 4 V * 1e6 / 32767 / 12 / 79.57)",
)
_KNIGHT_IMU_SOURCE = (
    "https://docs.neuropawn.tech/knight-board/data-format/ (retrieved 2026-12-25), "
    "IMU frame bytes 20-55. BrainFlow 915009af neuropawn/knight_imu.cpp:101-113."
)
_KNIGHT = MappingProxyType({"eeg_channels": _KNIGHT_EEG, "marker_channel": _MARKER})
_EXPLORE = MappingProxyType(
    {
        **{
            key: UnitCitation(
                unit, LIBRARY_CODE, f"{_BF}mentalab/explore.cpp:{EXPLORE_SOURCES[key]}"
            )
            for group in EXPLORE_MODALITIES.values()
            for key, _, _, unit in group
        },
        "marker_channel": _MARKER,
    }
)
# All three boards use the same serial decoder. The ExG names alias the same rows.
_FREEEEG = MappingProxyType(
    {
        "eeg_channels": UnitCitation(
            "uV",
            LIBRARY_CODE,
            f"{_BF}board_controller.cpp:164-171, freeeeg/freeeeg.cpp:137,172-177 "
            "(signed 24-bit counts times 2.5 V / (2^23 - 1) / 8 times 1e6, "
            "freeeeg/inc/freeeeg.h:39-40)",
        ),
        "marker_channel": _MARKER,
    }
)
_OPENBCI_EEG = UnitCitation(
    "uV", LIBRARY_CODE, f"{_BF}openbci/cyton.cpp:95-97 (4.5 V / (2^23 - 1) / gain * 1e6)"
)
_MUSE_BLED = MappingProxyType(
    {
        "eeg_channels": UnitCitation(
            "uV",
            LIBRARY_CODE,
            f"{_BF}muse/muse_bglib/muse_bglib_helper.cpp:621-622 ((v - 0x800) * 125 / 256)",
        ),
        "accel_channels": UnitCitation(
            "g",
            LIBRARY_CODE,
            f"{_BF}muse/muse_bglib/muse_bglib_helper.cpp:481-489 (raw / 16384)",
        ),
        "gyro_channels": UnitCitation(
            "deg/s",
            LIBRARY_CODE,
            f"{_BF}muse/muse_bglib/muse_bglib_helper.cpp:497-508, "
            "muse/inc/muse_constants.h:33 (0.007476)",
        ),
        "marker_channel": _MARKER,
    }
)
_MUSE_BLED_OPTICAL = MappingProxyType(
    {
        **_MUSE_BLED,
        # Only for recorded ancillary rows. The driver can emit after two of
        # three notifications, so this is not proof of three active sensors.
        "ppg_channels": UnitCitation(
            "1",
            LIBRARY_CODE,
            f"{_BF}muse/muse_bglib/muse_bglib_helper.cpp:545-578 (signed 24-bit counts)",
        ),
    }
)
_MUSE = {
    "eeg_channels": UnitCitation(
        "uV", LIBRARY_CODE, f"{_BF}muse/muse.cpp:670-671 ((v - 0x800) * 125 / 256)"
    ),
    "accel_channels": UnitCitation("g", LIBRARY_CODE, f"{_BF}muse/muse.cpp:741-746 (raw / 16384)"),
    "gyro_channels": UnitCitation(
        "deg/s",
        LIBRARY_CODE,
        f"{_BF}muse/muse.cpp:766-770, muse/inc/muse_constants.h:33 (0.007476)",
    ),
    "ppg_channels": UnitCitation(
        "1", LIBRARY_CODE, f"{_BF}muse/muse.cpp:807-808 (raw 24-bit counts)"
    ),
    "marker_channel": _MARKER,
}

#: Electrode sites of the BrainFlow boards whose EEG montage the hardware fixes (a headset or a
#: cap), in the order of each board's ``eeg_channels``. From the board descriptions of BrainFlow
#: 5.24.0 (commit 915009af, ``src/board_controller/brainflow_boards.cpp``, line of each board's
#: ``eeg_names`` below), pinned to :data:`AUDITED_BRAINFLOW_VERSION` by a test. Boards whose
#: electrodes the user places (Cyton, Cyton Daisy) list only OpenBCI's default montage and are
#: deliberately absent: their channels carry no site until the user declares one.
FIXED_MONTAGE_EEG_SITES: Mapping[int, tuple[str, ...]] = MappingProxyType(
    {
        7: ("T3", "T4", "O1", "O2"),  # BrainBit, :277
        18: ("T3", "T4", "O1", "O2"),  # BrainBit BLED112, :381
        8: ("Fz", "C3", "Cz", "C4", "Pz", "PO7", "Oz", "PO8"),  # Unicorn, :289
        21: ("TP9", "AF7", "AF8", "TP10"),  # Muse S over BLED, :402
        22: ("TP9", "AF7", "AF8", "TP10"),  # Muse 2 over BLED, :436
        ATHENA: ATHENA_SITES,  # Muse S Athena, :1178
        **NOTION_SITES,
        CROWN: CROWN_SITES,
        37: ("A2", "A1", "C4", "C3"),  # Enophone, :654
        38: ("TP9", "AF7", "AF8", "TP10"),  # Muse 2, :665
        39: ("TP9", "AF7", "AF8", "TP10"),  # Muse S, :699
        41: ("TP9", "AF7", "AF8", "TP10"),  # Muse 2016, :746
        42: ("TP9", "AF7", "AF8", "TP10"),  # Muse 2016 over BLED, :768
    }
)


_FIXED_MONTAGE_ROWS = (
    {
        info.board_id: info.eeg_channels
        for info in DEVICE_CATALOG.values()
        if info.board_id in FIXED_MONTAGE_EEG_SITES
    }
    | dict.fromkeys(NOTION_SITES, OSC_ROWS)
    | {ATHENA: ATHENA_EEG_ROWS}
)


def fixed_montage_sites(board_id: int | None, eeg_rows: Sequence[int]) -> dict[int, str]:
    """Return each EEG row's electrode site for a fixed-montage board, else an empty mapping.

    Require the audited row order. A permutation keeps the channel count
    but would attach a different electrode to each moved row.
    """
    if board_id is None:
        return {}
    sites = FIXED_MONTAGE_EEG_SITES.get(board_id)
    if sites is None or tuple(eeg_rows) != _FIXED_MONTAGE_ROWS.get(board_id):
        return {}
    return dict(zip(eeg_rows, sites, strict=True))


# The wrapper copies Sample.data directly. OYMotion defines the unit.
_SYNCHRONI_SOURCE = (
    "https://github.com/oymotion/SynchroniSDKPython/blob/"
    "dbecf48ab17afd33e8e216e92592fc758f393925/README.md#L277-L299 "
    "(retrieved 2026-12-26), BrainFlow 915009af "
    "third_party/synchroni/src/synchroni_wrapper.cpp:540-561"
)
_SYNCHRONI_EEG = UnitCitation(
    "uV", VENDOR_STATEMENT, _SYNCHRONI_SOURCE, "NTF_EEG = 0x10  # unit is uV"
)
_SYNCHRONI_ECG = UnitCitation(
    "uV", VENDOR_STATEMENT, _SYNCHRONI_SOURCE, "NTF_ECG = 0x11  # unit is uV"
)


#: Audited units of every generic row a catalogued BrainFlow board streams, by board id and
#: descriptor key. Such a row streams in its cited unit; a row of an audited board without an
#: entry here is refused as :data:`RAW_COUNTS_UNCALIBRATED` rather than labelled with a unit
#: nobody proved. Impedance and battery rows are cited in ``SOURCED_ROW_UNITS``.
CATALOGUED_ROW_CITATIONS: Mapping[int, Mapping[str, UnitCitation]] = MappingProxyType(
    {
        **{
            board: MappingProxyType(
                {
                    "eeg_channels": _SYNCHRONI_EEG,
                    **({"ecg_channels": _SYNCHRONI_ECG} if model.ecg else {}),
                    "marker_channel": _MARKER,
                }
            )
            for board, model in SYNCHRONI_RECORDINGS.items()
        },
        # CYTON_BOARD
        0: MappingProxyType(
            {
                "eeg_channels": _OPENBCI_EEG,
                "accel_channels": UnitCitation(
                    "g", LIBRARY_CODE, f"{_BF}openbci/cyton.cpp:55, :118-120 (0.002 / 16 g per LSB)"
                ),
                "marker_channel": _MARKER,
            }
        ),
        # GANGLION_BOARD
        1: MappingProxyType(
            {
                "eeg_channels": UnitCitation(
                    "uV",
                    LIBRARY_CODE,
                    f"{_BF}openbci/inc/ganglion.h:25, openbci/ganglion.cpp:450-452",
                ),
                "accel_channels": UnitCitation(
                    "g",
                    LIBRARY_CODE,
                    f"{_BF}openbci/inc/ganglion.h:24 (0.016), openbci/ganglion.cpp:417-423",
                ),
                "marker_channel": _MARKER,
            }
        ),
        # GANGLION_NATIVE_BOARD, firmware 3
        46: MappingProxyType(
            {
                "eeg_channels": UnitCitation(
                    "uV",
                    LIBRARY_CODE,
                    f"{_BF}openbci/inc/ganglion_native.h:119 (1.2 V times 1e6 / "
                    "(8388607 * 1.5 * 51)), openbci/ganglion_native.cpp:666-687",
                ),
                "accel_channels": UnitCitation(
                    "g",
                    LIBRARY_CODE,
                    f"{_BF}openbci/inc/ganglion_native.h:118 (0.016), "
                    "openbci/ganglion_native.cpp:625-637,674-676",
                ),
                "marker_channel": _MARKER,
            }
        ),
        # CYTON_DAISY_BOARD
        2: MappingProxyType(
            {
                "eeg_channels": UnitCitation(
                    "uV", LIBRARY_CODE, f"{_BF}openbci/cyton_daisy.cpp:103-105, :120-122"
                ),
                "accel_channels": UnitCitation(
                    "g", LIBRARY_CODE, f"{_BF}openbci/cyton_daisy.cpp:55, :154-169 (pairs averaged)"
                ),
                "marker_channel": _MARKER,
            }
        ),
        # BrainBit and the legacy BLED112 transport use different drivers.
        7: MappingProxyType(
            {
                "eeg_channels": UnitCitation(
                    "uV",
                    LIBRARY_CODE,
                    f"{_BF}neuromd/brainbit.cpp:415-418 (T3, T4, O1, O2 in volts times 1e6)",
                ),
                "marker_channel": _MARKER,
            }
        ),
        18: MappingProxyType(
            {
                "eeg_channels": UnitCitation(
                    "uV",
                    LIBRARY_CODE,
                    f"{_BF}neuromd/brainbit_bglib/callbacks.cpp:209-252 "
                    "(2.4 V times 1e6 divided by 0xFFFFF and gain 6)",
                ),
                "marker_channel": _MARKER,
            }
        ),
        9: MappingProxyType({"eeg_channels": _CALLIBRI_SIGNAL, "marker_channel": _MARKER}),
        10: MappingProxyType({"emg_channels": _CALLIBRI_SIGNAL, "marker_channel": _MARKER}),
        11: MappingProxyType({"ecg_channels": _CALLIBRI_SIGNAL, "marker_channel": _MARKER}),
        **dict.fromkeys(EXPLORE_BOARDS, _EXPLORE),
        57: _KNIGHT,
        KNIGHT_IMU: MappingProxyType(
            {
                **_KNIGHT,
                "accel_channels": UnitCitation(
                    "m/s2", VENDOR_STATEMENT, _KNIGHT_IMU_SOURCE, "Accelerometer X, Y, Z in m/s2"
                ),
                "gyro_channels": UnitCitation(
                    "rad/s", VENDOR_STATEMENT, _KNIGHT_IMU_SOURCE, "Gyroscope X, Y, Z in rad/s"
                ),
                "magnetometer_channels": UnitCitation(
                    "uT", VENDOR_STATEMENT, _KNIGHT_IMU_SOURCE, "Magnetometer X, Y, Z in microtesla"
                ),
            }
        ),
        17: _FREEEEG,  # FreeEEG32
        52: _FREEEEG,  # FreeEEG128
        65: _FREEEEG,  # IronBCI32
        # UNICORN_BOARD: g.tec's library delivers the values and BrainFlow copies them unscaled.
        8: MappingProxyType(
            {
                "eeg_channels": UnitCitation(
                    "uV",
                    VENDOR_STATEMENT,
                    f"{_UNICORN_README}, lines 105-112; BrainFlow copies the values unscaled "
                    f"({_BF}gtec/unicorn_board.cpp:175-182)",
                    claim="EEG channel 1 in microvolts",
                ),
                "accel_channels": UnitCitation(
                    "g",
                    VENDOR_STATEMENT,
                    f"{_UNICORN_README}, lines 113-115; BrainFlow copies the values unscaled "
                    f"({_BF}gtec/unicorn_board.cpp:184-189)",
                    claim="Accelerometer X in g",
                ),
                "gyro_channels": UnitCitation(
                    "deg/s",
                    VENDOR_STATEMENT,
                    f"{_UNICORN_README}, lines 116-118; BrainFlow copies the values unscaled "
                    f"({_BF}gtec/unicorn_board.cpp:191-196)",
                    claim="Gyroscope X in deg/s",
                ),
                "marker_channel": _MARKER,
            }
        ),
        # CROWN_BOARD
        23: MappingProxyType(
            {
                "eeg_channels": UnitCitation(
                    "uV",
                    VENDOR_STATEMENT,
                    "https://neurosity.co/guides/best-developer-use-cases-neurosity-sdk (retrieved "
                    "2026-12-05), the guide's table row for the raw EEG stream; BrainFlow copies "
                    f"the values unscaled ({_BF}neurosity/notion_osc.cpp:218-219)",
                    claim=".brainwaves('raw') | Microvolt readings from 8 channels",
                ),
                "marker_channel": _MARKER,
            }
        ),
        37: MappingProxyType(
            {
                "eeg_channels": UnitCitation(
                    "uV",
                    LIBRARY_CODE,
                    f"{_BF}enophone/enophone.cpp:159-177 (signed integer division by 256, "
                    "then times 5 V / 8388608 / 100 times 1e6)",
                ),
                "marker_channel": _MARKER,
            }
        ),
        # Muse 2016 has no ancillary preset. The two transports use distinct decoders.
        41: MappingProxyType(
            {
                key: _MUSE[key]
                for key in ("eeg_channels", "accel_channels", "gyro_channels", "marker_channel")
            }
        ),
        42: _MUSE_BLED,
        21: _MUSE_BLED_OPTICAL,
        22: _MUSE_BLED_OPTICAL,
        # MUSE_2_BOARD, MUSE_S_BOARD
        38: MappingProxyType(_MUSE),
        39: MappingProxyType(_MUSE),
        # EMOTIBIT_BOARD
        47: MappingProxyType(
            {
                "accel_channels": UnitCitation(
                    "g",
                    LIBRARY_CODE,
                    f"{_BF}emotibit/emotibit.cpp:238-248 (AX/AY/AZ); {_EBFW}EmotiBit.cpp:2654",
                ),
                "gyro_channels": UnitCitation(
                    "deg/s",
                    LIBRARY_CODE,
                    f"{_BF}emotibit/emotibit.cpp:250 (GX/GY/GZ); {_EBFW}EmotiBit.cpp:2690",
                ),
                "ppg_channels": UnitCitation(
                    "1",
                    LIBRARY_CODE,
                    f"{_BF}emotibit/emotibit.cpp:305-315 (PI/PR/PG); {_EBFW}EmotiBit.cpp:2914",
                ),
                "eda_channels": UnitCitation(
                    "uS",
                    LIBRARY_CODE,
                    f"{_BF}emotibit/inc/emotibit_defines.h:3 (EA); {_EBFW}EmotiBitEda.cpp:549",
                ),
                "temperature_channels": UnitCitation(
                    "Cel",
                    LIBRARY_CODE,
                    f"{_BF}emotibit/emotibit.cpp:352-354 (T1); {_EBFW}EmotiBit.cpp:2831",
                ),
                "marker_channel": _MARKER,
            }
        ),
        # SHIMMER3_BOARD: only GSR is converted. The accelerometer, gyroscope, temperature and
        # ECG rows hold raw ADC counts (shimmer/shimmer3.cpp:775-797, :823, :833-848), so they
        # are uncited and refused; the battery row is raw VBATT counts (:827-828).
        68: MappingProxyType(
            {
                "eda_channels": UnitCitation(
                    "uS",
                    LIBRARY_CODE,
                    f"{_BF}shimmer/shimmer3.cpp:712-740 (a fit per GSR range), :812-818; it "
                    "writes 0 where the range is invalid (:721-724) or the fit is not positive "
                    "(:737-738)",
                    not_reported=0.0,
                ),
                "marker_channel": _MARKER,
            }
        ),
    }
)


@dataclass(frozen=True)
class RefusedRows:
    """Rows a board declares that the adapter does not stream, and why.

    Attributes
    ----------
    preset : int
        BrainFlow preset the rows belong to.
    descriptor_key : str
        BrainFlow descriptor key that lists them.
    rows : tuple[int, ...]
        The refused row indices (rows another key already streams are not listed).
    reason : str
        Machine-readable reason: :data:`UNIT_NOT_CITED` or :data:`RAW_COUNTS_UNCALIBRATED`.
    """

    preset: int
    descriptor_key: str
    rows: tuple[int, ...]
    reason: str


#: BrainFlow input parameter that names each preset's recording for the playback board.
_PLAYBACK_FILE_PARAMS: Mapping[int, str] = MappingProxyType(
    {0: "file", 1: "file_aux", 2: "file_anc"}
)


@dataclass(frozen=True)
class BrainFlowPlayback:
    """A recording of an audited board, replayed through BrainFlow's playback board.

    ``files`` maps a BrainFlow preset (``0`` default, ``1`` auxiliary, ``2`` ancillary) to a
    file ``DataFilter.write_file`` wrote in that preset's row layout of the recorded board.
    BrainFlow replays the default preset from its ``file`` parameter, so preset ``0`` is
    required. Every supplied preset must have an audited layout for this board.

    Attributes
    ----------
    files : Mapping[int, Path]
        Recording files supplied to the playback board.

    Raises
    ------
    ValueError
        If a preset other than ``0``, ``1`` or ``2`` is given, or preset ``0`` is missing.
    """

    files: Mapping[int, Path]

    def __post_init__(self) -> None:
        """Validate the presets and freeze the mapping."""
        if any(type(preset) is not int for preset in self.files):
            raise ValueError("BrainFlow playback preset IDs must be integers")
        unknown = sorted(set(self.files) - set(_PLAYBACK_FILE_PARAMS))
        if unknown:
            raise ValueError(f"a BrainFlow playback replays presets 0, 1 and 2, not {unknown}")
        if 0 not in self.files:
            raise ValueError("a BrainFlow playback needs a default preset (0) recording")
        object.__setattr__(self, "files", MappingProxyType(dict(self.files)))


_PRESET_LABELS: dict[int, str] = {
    0: "default",
    1: "auxiliary",
    2: "ancillary",
}


FrameSink = Callable[[SignalFrame], None]
LossSink = Callable[[str], None]
ChunkSink = Callable[[str, Any, int], None]
"""Receives ``(preset_label, board_block, arrival_ns)`` for every block a frame is built from."""


@dataclass(frozen=True)
class BrainFlowPresetLayout:
    """Resolved channel layout for one BrainFlow board preset.

    Attributes
    ----------
    preset : int
        BrainFlow preset index (``0`` default, ``1`` auxiliary, ``2`` ancillary).
    preset_label : str
        Stable human-readable preset tag used in secondary stream identifiers.
    sample_rate_hz : float
        Nominal sampling rate reported by BrainFlow for this preset.
    row_indices : tuple[int, ...]
        Data matrix row indices mapped into canonical signal channels.
    channels : tuple[SignalChannel, ...]
        Canonical channel descriptors corresponding one-to-one with ``row_indices``.
    modalities : tuple[str, ...]
        Unique modality tags carried by this preset (e.g. ``"eeg"``, ``"ppg"``, ``"accel"``).
    timestamp_channel : int | None
        Row index of BrainFlow's hardware/driver timestamp channel, if declared.
    refused : tuple[RefusedRows, ...]
        Rows of this preset the adapter does not stream, with the reason.
    not_reported : tuple[float | None, ...]
        Per channel, the driver's placeholder value before the device first reports, or
        ``None``; empty when no channel has one.
    """

    preset: int
    preset_label: str
    sample_rate_hz: float
    row_indices: tuple[int, ...]
    channels: tuple[SignalChannel, ...]
    modalities: tuple[str, ...]
    timestamp_channel: int | None
    refused: tuple[RefusedRows, ...] = ()
    not_reported: tuple[float | None, ...] = ()


@dataclass
class _PresetStreamState:
    """Mutable per-preset framing and clock-drift state for one active board session."""

    layout: BrainFlowPresetLayout
    stream_id: str
    factory: SignalFrameFactory
    sequence: int = 0
    anchor_source_ns: int | None = None
    anchor_monotonic_ns: int | None = None
    last_source_ts_ns: int | None = None


def default_poll_interval_s(sample_rate_hz: float) -> float:
    """Return the bounded adaptive poll interval in seconds for ``sample_rate_hz``.

    Boards sampling at ``>= 250 Hz`` default to ``6 ms`` (inside the ``4–8 ms``
    low-latency band); slower boards scale proportionally within ``[8 ms, 50 ms]``.
    """
    if not math.isfinite(sample_rate_hz) or sample_rate_hz <= 0.0:
        return FALLBACK_POLL_INTERVAL_S
    if sample_rate_hz >= HIGH_RATE_THRESHOLD_HZ:
        return HIGH_RATE_DEFAULT_POLL_S
    return round(max(0.008, min(FALLBACK_POLL_INTERVAL_S, 2.0 / sample_rate_hz)), 4)


def _extract_channel_rows(raw: object) -> list[int]:
    """Normalise a scalar or sequence BrainFlow descriptor entry to non-negative row indices."""
    if isinstance(raw, int) and not isinstance(raw, bool):
        return [raw] if raw >= 0 else []
    if isinstance(raw, Sequence) and not isinstance(raw, (str, bytes)):
        return [
            idx for idx in raw if isinstance(idx, int) and not isinstance(idx, bool) and idx >= 0
        ]
    return []


# Catalogue fallback requires both a replay path and audited units. In particular,
# generic accelerometer units would label BrainAlive's raw counts as g.
_NO_CATALOGUE_REPLAY = PINNED_HARDWARE_IDS.difference(
    info.board_id
    for info in DEVICE_CATALOG.values()
    if info.brainflow_replayable and info.board_id in CATALOGUED_ROW_CITATIONS
)


_NO_GENERIC_FALLBACK = _NO_CATALOGUE_REPLAY.union(SYNCHRONI_RECORDINGS)


# Offline descriptor evidence does not authorise opening these devices.
# The catalogue has no connection path for them. Never use the fallback
# EEG rows when a recording lacks a supported descriptor.
_ATHENA_EXG = UnitCitation(
    "uV",
    LIBRARY_CODE,
    f"{_BF}muse/inc/muse_athena_constants.h:14 (1450 / 16383), "
    "muse/muse_athena.cpp:782-793, docs/DataFormatDesc.rst:9",
)
_ATHENA_MOTION = (
    f"{_BF}muse/muse_athena.cpp:805-839, muse/inc/muse_athena_constants.h:12-13. "
    "https://choosemuse.com/products/muse-s-athena (52 Hz, g and degrees/s, 2026-12-26)"
)
_GALEA_EXG = UnitCitation(
    "uV", LIBRARY_CODE, f"{_BF}openbci/galea.cpp:448-451 (per-channel gain and 1e6)"
)
_RECORDING_ROWS: Mapping[tuple[int, int], Mapping[str, UnitCitation]] = MappingProxyType(
    {
        (GALEA, 0): MappingProxyType(
            {
                "eeg_channels": _GALEA_EXG,
                "emg_channels": _GALEA_EXG,
                "eog_channels": _GALEA_EXG,
                "marker_channel": _MARKER,
            }
        ),
        (GALEA, 1): MappingProxyType(
            {
                "eda_voltage": UnitCitation(
                    "V", LIBRARY_CODE, f"{_BF}openbci/galea.cpp:481-493 (eda_volts)"
                ),
                "ppg_channels": UnitCitation(
                    "1", LIBRARY_CODE, f"{_BF}openbci/galea.cpp:479-490 (red and IR counts)"
                ),
                "marker_channel": _MARKER,
            }
        ),
        (4, 0): MappingProxyType(
            {
                "eeg_channels": UnitCitation(
                    "uV",
                    LIBRARY_CODE,
                    f"{_BF}openbci/inc/ganglion_wifi.h:13, ganglion_wifi.cpp:192",
                ),
                "accel_channels": UnitCitation(
                    "g",
                    LIBRARY_CODE,
                    f"{_BF}openbci/inc/ganglion_wifi.h:12 (experimental factor), "
                    "ganglion_wifi.cpp:203-213",
                ),
                "marker_channel": _MARKER,
            }
        ),
        (CYTON_WIFI, 0): MappingProxyType(
            {
                "eeg_channels": UnitCitation(
                    "uV", LIBRARY_CODE, f"{_BF}openbci/cyton_wifi.cpp:106-110 (per-channel gain)"
                ),
                "accel_channels": UnitCitation(
                    "g", LIBRARY_CODE, f"{_BF}openbci/cyton_wifi.cpp:70,131-138 (0.002 / 16)"
                ),
                "marker_channel": _MARKER,
            }
        ),
        (DAISY_WIFI, 0): MappingProxyType(
            {
                "eeg_channels": UnitCitation(
                    "uV", LIBRARY_CODE, f"{_BF}openbci/cyton_daisy_wifi.cpp:118-137 (both banks)"
                ),
                "accel_channels": UnitCitation(
                    "g", LIBRARY_CODE, f"{_BF}openbci/cyton_daisy_wifi.cpp:69,156-194 (0.002 / 16)"
                ),
                "marker_channel": _MARKER,
            }
        ),
        (NTL_WIFI, 0): MappingProxyType(
            {
                "eeg_channels": UnitCitation(
                    "uV",
                    LIBRARY_CODE,
                    f"{_BF}ntl/inc/ntl_wifi.h:7-12 (fixed gain 24), ntl/ntl_wifi.cpp:90-93",
                ),
                "marker_channel": _MARKER,
            }
        ),
        (AAVAA_V3, 0): MappingProxyType(
            {
                "eeg_channels": UnitCitation(
                    "uV",
                    LIBRARY_CODE,
                    f"{_BF}aavaa/inc/aavaa_v3.h:39-41 (assumes 12), aavaa/aavaa_v3.cpp:541-548",
                ),
                "marker_channel": _MARKER,
            }
        ),
        (BIOLISTENER, 0): MappingProxyType(
            {
                "eeg_channels": UnitCitation(
                    "uV", LIBRARY_CODE, f"{_BF}biolistener/biolistener.cpp:220-234,335-360"
                ),
                "marker_channel": _MARKER,
            }
        ),
        (BIOLISTENER, 1): MappingProxyType(
            {
                **{
                    key: UnitCitation(unit, LIBRARY_CODE, BIOLISTENER_IMU)
                    for key, _, _, unit in BIOLISTENER_AUXILIARY
                },
                "marker_channel": _MARKER,
            }
        ),
        (ATHENA, 0): MappingProxyType(
            {"eeg_channels": _ATHENA_EXG, "other_channels": _ATHENA_EXG, "marker_channel": _MARKER}
        ),
        (ATHENA, 1): MappingProxyType(
            {
                "accel_channels": UnitCitation("g", LIBRARY_CODE, _ATHENA_MOTION),
                "gyro_channels": UnitCitation("deg/s", LIBRARY_CODE, _ATHENA_MOTION),
                "marker_channel": _MARKER,
            }
        ),
        (ATHENA, 2): MappingProxyType(
            {
                "optical_channels": UnitCitation(
                    "1",
                    LIBRARY_CODE,
                    f"{_BF}muse/muse_athena.cpp:853-870 (20-bit counts), "
                    "muse/inc/muse_athena_constants.h:16 (factor 1)",
                ),
                "marker_channel": _MARKER,
            }
        ),
    }
)


def _audited_rows(board_id: int | None, preset: int) -> Mapping[str, UnitCitation] | None:
    """Resolve citations for a catalogued board or a specific recording preset."""
    if board_id is None:
        return None
    return CATALOGUED_ROW_CITATIONS.get(board_id, _RECORDING_ROWS.get((board_id, preset)))


def _descriptor_rate(
    preset: int,
    descr: Mapping[str, Any],
    fallback_rate_hz: float,
    board_id: int | None,
    installed_version: str | None,
) -> float | None:
    """Resolve a rate only for descriptors whose board version permits streaming."""
    if (
        board_id is not None
        and board_id in SHIELD_RECORDINGS
        and not matches_shield_recording(board_id, preset, descr)
    ):
        return None
    if board_id == ATHENA and not matches_athena(preset, descr):
        return None
    if board_id == GALEA and not matches_galea(preset, descr):
        return None
    if board_id == AAVAA_V3 and not matches_aavaa(preset, descr):
        return None
    if board_id == CROWN and not matches_crown(preset, descr):
        return None
    if board_id == BIOLISTENER and not matches_biolistener(preset, descr):
        return None
    model = SYNCHRONI_RECORDINGS.get(board_id) if board_id is not None else None
    if model is not None and not matches_recording(model, preset, descr):
        return None
    if board_id in _NO_CATALOGUE_REPLAY and (board_id, preset) not in _RECORDING_ROWS:
        return None
    if board_id in PINNED_HARDWARE_IDS and installed_version != AUDITED_BRAINFLOW_VERSION:
        # Units proved for one release say nothing about another.
        return None
    raw_rate = descr.get("sampling_rate", fallback_rate_hz)
    rate_hz = (
        float(raw_rate)
        if isinstance(raw_rate, (int, float))
        and not isinstance(raw_rate, bool)
        and math.isfinite(float(raw_rate))
        and float(raw_rate) > 0.0
        else fallback_rate_hz
    )
    return rate_hz if rate_hz > 0.0 else None


def _descriptor_sites(board_id: int | None, descr: Mapping[str, Any]) -> dict[int, str]:
    """Check the original row list and names before labelling any EEG channel."""
    if board_id is None or board_id not in FIXED_MONTAGE_EEG_SITES:
        return {}
    raw = descr.get("eeg_channels")
    rows = _extract_channel_rows(raw)
    sites = fixed_montage_sites(board_id, rows)
    if not isinstance(raw, Sequence) or len(raw) != len(rows):
        return {}
    if not sites or descr.get("eeg_names") != ",".join(sites.values()):
        return {}
    return sites


def _preset_rows(
    board_id: int | None, preset: int, descr: Mapping[str, Any]
) -> tuple[Mapping[str, Any], tuple[tuple[str, str, str, str], ...]]:
    """Choose a descriptor vocabulary before interpreting overloaded row keys."""
    if board_id == ATHENA:
        return descr, (*ATHENA_ROWS[preset], _MARKER_MODALITY)
    if board_id == GALEA and preset == 1:
        return {**descr, "eda_voltage": descr["eda_channels"][0]}, (
            *GALEA_AUXILIARY,
            _MARKER_MODALITY,
        )
    if board_id == BIOLISTENER and preset == 1:
        return descr, (*BIOLISTENER_AUXILIARY, _MARKER_MODALITY)
    if board_id in EXPLORE_BOARDS:
        return descr, (*EXPLORE_MODALITIES.get(preset, ()), _MARKER_MODALITY)
    if board_id == KNIGHT_IMU:
        return {**descr, **knight_motion_rows(descr)}, (
            _EEG_MODALITY,
            *KNIGHT_AXES,
            _MARKER_MODALITY,
        )
    return descr, _BRAINFLOW_MODALITIES


def _claim_rows(descr: Mapping[str, Any], key: str, seen_rows: set[int]) -> tuple[int, ...]:
    """Reserve each physical row for its first key, even if its unit is refused."""
    raw = descr.get(key)
    if raw is None:
        return ()
    rows = []
    for row in _extract_channel_rows(raw):
        if row not in seen_rows:
            seen_rows.add(row)
            rows.append(row)
    return tuple(rows)


def _preset_refusals(
    board_id: int | None, preset: int, descr: Mapping[str, Any], seen_rows: set[int]
) -> list[RefusedRows]:
    """Explain device-specific rows excluded from the calibrated preset."""
    refused: list[RefusedRows] = []
    if board_id == GALEA and preset == 1:
        # Row 1 is already taken as volts. The driver scales the other rows
        # without naming their output units. Battery follows the general rule.
        for key in (
            "eda_channels",
            "temperature_channels",
            "accel_channels",
            "gyro_channels",
            "magnetometer_channels",
        ):
            refused.append(
                RefusedRows(preset, key, _claim_rows(descr, key, seen_rows), UNIT_NOT_CITED)
            )
    if board_id in SHIELD_RECORDINGS:
        # Analog mode stores ADC counts without an engineering unit.
        refused.append(
            RefusedRows(
                preset,
                "analog_channels",
                _claim_rows(descr, "analog_channels", seen_rows),
                RAW_COUNTS_UNCALIBRATED,
            )
        )
    if board_id == AAVAA_V3:
        # The driver divides rotation by 100 without stating a physical unit.
        refused.append(
            RefusedRows(
                preset,
                "rotation_channels",
                _claim_rows(descr, "rotation_channels", seen_rows),
                UNIT_NOT_CITED,
            )
        )
    return refused


class _ChannelRows(NamedTuple):
    """Physical rows admitted together under the same measurement and unit policy."""

    rows: tuple[int, ...]
    modality: str
    measure_id: str
    unit_ucum: str
    not_reported: float | None = None


def _select_channel_rows(
    board_id: int | None,
    preset: int,
    descr: Mapping[str, Any],
    preset_rows: Sequence[tuple[str, str, str, str]],
) -> tuple[list[_ChannelRows], list[RefusedRows]]:
    """Assign each physical row once, before any channel or montage label is created."""
    admitted: list[_ChannelRows] = []
    refused: list[RefusedRows] = []
    seen_rows: set[int] = set()
    audited = _audited_rows(board_id, preset)

    for key, modality, measure_id, unit in preset_rows:
        rows = _claim_rows(descr, key, seen_rows)
        if not rows:
            continue
        if audited is None:
            admitted.append(_ChannelRows(rows, modality, measure_id, unit))
            continue
        citation = audited.get(key)
        if citation is None:
            refused.append(RefusedRows(preset, key, rows, RAW_COUNTS_UNCALIBRATED))
            continue
        admitted.append(
            _ChannelRows(rows, modality, measure_id, citation.unit_ucum, citation.not_reported)
        )

    # Preset exclusions take precedence over any later impedance or battery alias.
    refused.extend(_preset_refusals(board_id, preset, descr, seen_rows))
    for key in _BOARD_SPECIFIC_KEYS:
        rows = _claim_rows(descr, key, seen_rows)
        if not rows:
            continue
        source = SOURCED_ROW_UNITS.get((board_id, key)) if board_id is not None else None
        if source is None:
            refused.append(RefusedRows(preset, key, rows, UNIT_NOT_CITED))
            continue
        admitted.append(
            _ChannelRows(
                rows, source.modality, source.measure_id, source.unit_ucum, source.not_reported
            )
        )
    return admitted, refused


def _assemble_channels(
    groups: Sequence[_ChannelRows], sites: Mapping[int, str]
) -> tuple[list[int], list[SignalChannel], list[float | None]]:
    """Keep row indices, channel metadata and placeholder values in lockstep."""
    row_indices: list[int] = []
    channels: list[SignalChannel] = []
    placeholders: list[float | None] = []
    for rows, modality, measure_id, unit, placeholder in groups:
        for row in rows:
            row_indices.append(row)
            channels.append(
                SignalChannel(
                    channel_id=f"{modality}.channel.{row}",
                    measure_id=measure_id,
                    unit_ucum=unit,
                    body_site=sites.get(row) if modality == "eeg" else None,
                )
            )
            placeholders.append(placeholder)
    return row_indices, channels, placeholders


def parse_brainflow_descriptor(
    preset: int,
    descr: Mapping[str, Any],
    fallback_rate_hz: float = 0.0,
    *,
    board_id: int | None = None,
    installed_version: str | None = INSTALLED_BRAINFLOW_VERSION,
    exg_montage: Mapping[int, ExgModality] | None = None,
) -> BrainFlowPresetLayout | None:
    """Convert one BrainFlow board descriptor mapping into a :class:`BrainFlowPresetLayout`.

    Named hardware descriptors require their original board ID, preset, row
    count and rate. A matching identity still requires a unit audit.
    Impedance and battery rows stream only when ``board_id`` has a cited unit for them. A
    catalogued board (one in :data:`CATALOGUED_ROW_CITATIONS`) streams each generic row in its
    cited unit, and only with a citation. A refused row cannot reappear under
    a later descriptor key. Rows that do not stream are listed in
    :attr:`BrainFlowPresetLayout.refused`. If ``installed_version`` (by default the installed
    BrainFlow) is not :data:`AUDITED_BRAINFLOW_VERSION`, a catalogued board has no layout at all.

    ``exg_montage`` assigns an advertised ExG modality to a shared physical row
    after the version and unit checks. It preserves the row's samples and unit.
    """
    if not matches_identity(board_id, preset, descr):
        return None
    rate_hz = _descriptor_rate(preset, descr, fallback_rate_hz, board_id, installed_version)
    if rate_hz is None:
        return None

    descr, preset_rows = _preset_rows(board_id, preset, descr)
    sites = _descriptor_sites(board_id, descr)
    groups, refused = _select_channel_rows(board_id, preset, descr, preset_rows)
    row_indices, channels, placeholders = _assemble_channels(groups, sites)

    # Validate a requested montage even when the unit audit admitted no rows.
    if exg_montage:
        advertised_rows: dict[ExgModality, list[int]] = {
            modality: _extract_channel_rows(descr.get(key))
            for modality, key in EXG_DESCRIPTOR_KEYS.items()
        }
        channels = apply_brainflow_exg_montage(
            row_indices, channels, exg_montage, advertised_rows, sites
        )
        modalities = tuple(
            dict.fromkeys(channel.channel_id.split(".", 1)[0] for channel in channels)
        )
    else:
        modalities = tuple(dict.fromkeys(group.modality for group in groups))
    if not row_indices:
        return None

    ts_rows = _extract_channel_rows(descr.get("timestamp_channel"))
    timestamp_channel = ts_rows[0] if ts_rows else None
    return BrainFlowPresetLayout(
        preset=preset,
        preset_label=_PRESET_LABELS.get(preset, f"preset_{preset}"),
        sample_rate_hz=rate_hz,
        row_indices=tuple(row_indices),
        channels=tuple(channels),
        modalities=modalities,
        timestamp_channel=timestamp_channel,
        refused=tuple(refused),
        not_reported=(tuple(placeholders) if any(p is not None for p in placeholders) else ()),
    )


def not_reported_quality(
    layout: BrainFlowPresetLayout, channels: Sequence[Sequence[float]]
) -> list[QualityAnnotation]:
    """Mark each channel whose samples hold the driver's not-yet-reported placeholder.

    The values stay as the board sent them; the annotation says they are not measurements. It is
    a ``warning``, not ``invalid``: :class:`~fluctara.devices.acquisition.AcquisitionMonitor`
    treats any ``invalid`` item as frame-wide, and these rows share a preset (and so a frame)
    with measured channels.
    """
    quality: list[QualityAnnotation] = []
    for index, placeholder in enumerate(layout.not_reported):
        if placeholder is None:
            continue
        values = channels[index]
        count = sum(1 for value in values if value == placeholder)
        if count:
            quality.append(
                QualityAnnotation(
                    code=NOT_REPORTED,
                    severity=QualitySeverity.WARNING,
                    channel_index=index,
                    detail=(
                        f"{count} of {len(values)} samples hold {placeholder:g}, the value this "
                        "board's driver writes before the device first reports"
                    ),
                )
            )
    return quality


@contextlib.contextmanager
def _loading_controller() -> Iterator[None]:
    """Translate loader failures without exposing local paths or masking BrainFlowError."""
    try:
        yield
    except (ImportError, OSError) as exc:
        raise RuntimeError(
            "brainflow unusable in this environment. The native BoardController library "
            f"could not load. {INSTALL_DEVICE_PACKAGES}"
        ) from exc


def require_brainflow_runtime(missing_message: str) -> None:
    """Load the native controller before creating a board handle.

    Parameters
    ----------
    missing_message : str
        Operation-specific guidance if the Python binding is absent.

    Raises
    ------
    RuntimeError
        The binding or its native library cannot be loaded.
    """
    if not HAS_BRAINFLOW:
        raise RuntimeError(missing_message)
    # BoardShim also consults the controller during destruction. A first load
    # in prepare_session would leave a handle that cannot clean itself up.
    with _loading_controller():
        BoardShim.get_version()


def _board_presets(board_id: int, presets: Collection[int] | None) -> list[int]:
    """Discover the board presets in default-first order and apply the replay filter."""
    raw_presets: list[int] = [0]
    try:
        candidate = BoardShim.get_board_presets(board_id)
        # Invariant: BrainFlow answers with a list of numbers for every board it knows.
        listed = isinstance(candidate, Sequence) and not isinstance(candidate, (str, bytes))
        if listed:  # pragma: no branch - see the invariant above
            ints = [int(p) for p in candidate if isinstance(p, int) and not isinstance(p, bool)]
            raw_presets = sorted(set(ints or [0]), key=lambda p: (0 if p == 0 else 1, p))
    except ImportError, OSError:
        # No controller can answer the default-preset query either.
        return []
    except Exception as exc:
        logger.warning("BrainFlow preset discovery failed for board_id=%s: %s", board_id, exc)
    if presets is not None:
        raw_presets = [preset for preset in raw_presets if preset in presets]

    return raw_presets


def describe_brainflow_presets(
    board_id: int,
    *,
    fallback_rate_hz: float = 0.0,
    presets: Collection[int] | None = None,
    installed_version: str | None = INSTALLED_BRAINFLOW_VERSION,
    exg_montage: BrainFlowExgMontage | None = None,
    live: bool = False,
) -> list[BrainFlowPresetLayout]:
    """Query BrainFlow dynamically for every distinct-modality preset of ``board_id``.

    A recording-only descriptor never supplies a live layout.
    For usable boards, the default preset is retained when present. Additional presets
    (auxiliary / ancillary) are included whenever they introduce at least one
    modality not already covered by an earlier preset, so boards such as Muse 2/S
    and EmotiBit stream all native modalities while boards whose default preset is
    already complete (such as ``SYNTHETIC_BOARD``) do not emit duplicate streams.
    ``presets``, when given, keeps only those presets (a replay streams the presets it has
    recordings for). An explicit ``exg_montage`` keeps its named presets when the
    descriptor admits the requested assignments.

    Parameters
    ----------
    board_id : int
        BrainFlow board identifier used to resolve channel metadata.
    fallback_rate_hz : float
        Sampling rate in hertz when board metadata is unavailable.
    presets : Collection[int] | None
        Board presets available for channel discovery.
    installed_version : str | None
        BrainFlow version associated with the board metadata.
    exg_montage : BrainFlowExgMontage | None
        Electrode layout for the board's EXG channels.
    live : bool
        Exclude rows disabled by the board's default startup command.

    Returns
    -------
    list[BrainFlowPresetLayout]
        Channel layouts for each available board preset.

    Raises
    ------
    ValueError
        The montage names an unavailable preset or an unsupported row assignment.
    """
    if not HAS_BRAINFLOW or (live and board_id in _NO_GENERIC_FALLBACK):
        return []
    raw_presets = _board_presets(board_id, presets)
    layouts: list[BrainFlowPresetLayout] = []
    covered_modalities: set[str] = set()
    for preset in raw_presets:
        try:
            descr = BoardShim.get_board_descr(board_id, preset)
        except Exception as exc:
            logger.warning(
                "BrainFlow descriptor lookup failed for board_id=%s preset=%s: %s",
                board_id,
                preset,
                exc,
            )
            continue
        # Invariant: BrainFlow describes every preset of every board as a mapping.
        if not isinstance(descr, Mapping):  # pragma: no cover - see the invariant above
            continue
        # Ganglion firmware 3.0.2 (b6058e62) starts with useAccel false
        # (OpenBCI_Ganglion_Library.cpp:1332). The native driver sends b
        # without enabling motion. Retain the rows for external recordings.
        if live and board_id == 46:
            descr = {**descr, "accel_channels": []}
        assignments = exg_montage.for_preset(preset) if exg_montage is not None else None
        layout = parse_brainflow_descriptor(
            preset,
            descr,
            fallback_rate_hz,
            board_id=board_id,
            installed_version=installed_version,
            exg_montage=assignments,
        )
        if layout is None:
            continue
        new_modalities = set(layout.modalities) - covered_modalities
        if preset == 0 or new_modalities or assignments:
            layouts.append(layout)
            covered_modalities.update(layout.modalities)
    if exg_montage is not None:
        unavailable = {entry.preset for entry in exg_montage.root} - {
            layout.preset for layout in layouts
        }
        if unavailable:
            raise ValueError("BrainFlow ExG montage names an unavailable preset")
    return layouts


class BrainFlowAdapter:
    """Deliver canonical frames from a catalogue entry or an audited local recording."""

    def __init__(
        self,
        device_info: DeviceInfo | int,
        *,
        poll_interval_s: float | None = None,
        playback: BrainFlowPlayback | None = None,
        installed_version: str | None = INSTALLED_BRAINFLOW_VERSION,
        exg_montage: BrainFlowExgMontage | None = None,
    ) -> None:
        """Prepare an unconnected, non-streaming adapter for ``device_info``.

        Parameters
        ----------
        device_info : DeviceInfo | int
            Catalogue entry or a recording-only BrainFlow board ID. An ID requires
            playback files for audited presets and never opens hardware.
        poll_interval_s : float | None
            Optional explicit poll interval in seconds within
            ``[MIN_POLL_INTERVAL_S, MAX_POLL_INTERVAL_S]`` (``4–250 ms``). When
            omitted, the interval adapts to the board's sampling rate (``6 ms`` at
            ``>= 250 Hz``).
        playback : BrainFlowPlayback | None
            Optional recording of this board to replay through BrainFlow's playback board
            instead of opening the board. Its frames are marked simulated.
        installed_version : str | None
            The BrainFlow release to check the audited units against; by default the
            installed one (:data:`INSTALLED_BRAINFLOW_VERSION`).
        exg_montage : BrainFlowExgMontage | None
            Optional assignments for shared ExG channels on this connection.

        Raises
        ------
        ValueError
            If the poll interval is invalid, or an ID lacks an audited recording.
        """
        if poll_interval_s is not None and (
            isinstance(poll_interval_s, bool)
            or not math.isfinite(poll_interval_s)
            or not (MIN_POLL_INTERVAL_S <= poll_interval_s <= MAX_POLL_INTERVAL_S)
        ):
            raise ValueError(
                f"poll_interval_s must be finite and within "
                f"[{MIN_POLL_INTERVAL_S}, {MAX_POLL_INTERVAL_S}] seconds"
            )
        self._info: DeviceInfo | RecordedBoard
        if isinstance(device_info, int):
            if playback is None:
                raise ValueError("A numeric BrainFlow ID requires playback files")
            if device_info not in RECORDING_BOARDS:
                raise ValueError("No recording-only profile for this BrainFlow ID")
            if any((device_info, preset) not in _RECORDING_ROWS for preset in playback.files):
                raise ValueError("The recording includes an unaudited preset")
            self._info = RECORDING_BOARDS[device_info]
        else:
            self._info = device_info
        self._playback = playback
        self._exg_montage = exg_montage
        self._installed_version = installed_version
        self._configured_poll_interval_s = poll_interval_s
        self._active_poll_interval_s = (
            poll_interval_s
            if poll_interval_s is not None
            else default_poll_interval_s(float(self._info.sample_rate))
        )
        self._board: BoardShim | None = None
        self._params: BrainFlowInputParams | None = None
        self._connected = False
        self._streaming = False
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._samples_received = 0
        self._short_frame_drops = 0
        self._session = 0
        self._lost_reason: str | None = None
        self._preset_streams: list[_PresetStreamState] = self._fallback_preset_streams()

    @property
    def is_connected(self) -> bool:
        """Whether the board session is open."""
        return self._connected

    @property
    def is_streaming(self) -> bool:
        """Whether the board is streaming."""
        return self._streaming

    @property
    def samples_received(self) -> int:
        """Number of samples polled from the board across active presets so far."""
        return self._samples_received

    @property
    def short_frame_drops(self) -> int:
        """Number of non-empty board reads dropped because row count was below the preset layout."""
        return self._short_frame_drops

    @property
    def lost_reason(self) -> str | None:
        """Why the last stream ended on its own, or ``None`` while none has been lost."""
        return self._lost_reason

    @property
    def is_playback(self) -> bool:
        """Whether this adapter replays a recording instead of opening the board."""
        return self._playback is not None

    @property
    def refused_rows(self) -> tuple[RefusedRows, ...]:
        """Rows the streamed presets declare that this adapter does not stream."""
        return tuple(refused for state in self._preset_streams for refused in state.layout.refused)

    @property
    def poll_interval_s(self) -> float:
        """Return the active polling interval in seconds."""
        return self._active_poll_interval_s

    @property
    def stream_id(self) -> str:
        """The primary ``stream_id`` every default-preset frame of this adapter carries."""
        if isinstance(self._info, RecordedBoard) or self._info.board_id in RECORDING_BOARDS:
            return f"brainflow:recording:{self._info.board_id}"
        return f"brainflow:{self._info.device_type.value}"

    @property
    def stream_ids(self) -> tuple[str, ...]:
        """Return every ``stream_id`` emitted by this adapter across its active presets."""
        if not self._preset_streams:
            return (self.stream_id,)
        return tuple(state.stream_id for state in self._preset_streams)

    @property
    def active_modalities(self) -> tuple[str, ...]:
        """Return the sorted unique signal modalities discovered for this adapter."""
        mods = {m for state in self._preset_streams for m in state.layout.modalities}
        return tuple(sorted(mods))

    def connection_layouts(
        self, serial_port: str | None = None, mac_address: str | None = None
    ) -> list[BrainFlowPresetLayout]:
        """Resolve the streams a connection will open without starting hardware.

        Each recording file needs an audited layout. A missing preset raises
        ``RequestRefusal``, as does a version mismatch on a file-only board.

        Catalogue boards distinguish version errors from transport errors.
        Layout resolution raises ``BrainFlowVersionUnauditedError`` if the installed
        BrainFlow version differs from the audited release. Before a live Explore
        session, ``validate_explore_transport`` requires a paired Bluetooth address. A
        transport that needs another port or address raises ``RequestRefusal``.

        Parameters
        ----------
        serial_port : str | None
            Serial port of a local dongle or board.
        mac_address : str | None
            Bluetooth selector where supported by the driver.

        Returns
        -------
        list[BrainFlowPresetLayout]
            Enabled streams for the default startup command or the supplied playback files.
        """
        board = self._info.board_id
        if self._playback is not None:
            return self._resolve_layouts()
        # BrainFlow 5.24.0 docs/SupportedBoards.rst:797-818,963-980.
        # Muse S and Muse 2 start with p21 on both transports. The optical
        # preset needs a separate command even when the descriptor lists it.
        layouts = self._resolve_layouts((0, 1) if board in (21, 22, 38, 39) else None, live=True)
        validate_live_selector(board, serial_port, mac_address)
        return layouts

    def _session_board(self, params: BrainFlowInputParams) -> int:
        """Select the native board and bind recording files only to the playback board."""
        if self._playback is None:
            return self._info.board_id
        # Different presets can have identical widths but unrelated physical units.
        for first, second in combinations(self._playback.files.values(), 2):
            if first.samefile(second):
                raise RequestRefusal("BrainFlow playback presets require distinct files")
        for preset, path in self._playback.files.items():
            setattr(params, _PLAYBACK_FILE_PARAMS[preset], str(path))
        params.master_board = self._info.board_id
        return int(BoardIds.PLAYBACK_FILE_BOARD.value)

    def connect(self, serial_port: str | None = None, mac_address: str | None = None) -> None:
        """Open the selected board or local recording on a user-local runtime.

        A replay (``playback``) opens BrainFlow's playback board with this board as its
        ``master_board`` instead, under the same guards. If two presets refer
        to the same file, the adapter raises ``RequestRefusal`` before opening it.

        Live Muse BLED connections require a dongle port. Live Explore connections
        require a paired classic Bluetooth address. Invalid selectors raise
        ``RequestRefusal`` before opening the board.

        Parameters
        ----------
        serial_port : str | None
            Serial interface to use for the board connection.
        mac_address : str | None
            Hardware address used to select the board.

        Raises
        ------
        DeviceNotIntegratedError
            If the catalogue records no local BrainFlow path for the device. BrainFlow reads
            board ``-1`` as its synthetic board, so opening one here would answer with
            generated samples under the device's name.
        DeviceHasNoStreamError
            If the board declares no row this adapter can stream; it is not opened. Its
            subclass :class:`~fluctara.devices.errors.BrainFlowVersionUnauditedError` is raised
            when the installed BrainFlow is not the release the board's units were audited
            against.
        LocalHardwareRuntimeRequiredError
            If the process runs under the hosted production profile where local hardware
            transports are disabled.

        Notes
        -----
        The runtime check raises ``RuntimeError`` if BrainFlow or its native
        controller is unavailable. Driver errors during board preparation propagate.
        """
        # A recording opens only PLAYBACK_FILE_BOARD. Never use that permission
        # for the original transport, even when its channel units remain audited.
        if not isinstance(self._info, RecordedBoard):
            allowed = (
                self._info.brainflow_connectable
                if self._playback is None
                else self._info.brainflow_replayable
            )
            if not allowed:
                raise DeviceNotIntegratedError(self._info)
        if not local_hardware_transports_enabled():
            raise LocalHardwareRuntimeRequiredError()
        require_brainflow_runtime(f"brainflow not installed. {INSTALL_DEVICE_PACKAGES}")
        layouts = self.connection_layouts(serial_port, mac_address)
        if not layouts and isinstance(self._info, DeviceInfo):
            raise DeviceHasNoStreamError(self._info)
        self._params = BrainFlowInputParams()
        if serial_port:
            self._params.serial_port = serial_port
        if mac_address:
            self._params.mac_address = mac_address
        board_id = self._session_board(self._params)

        with _loading_controller():
            board = BoardShim(board_id, self._params)
            board.prepare_session()
        self._board = board
        self._session += 1
        self._preset_streams = [self._make_preset_state(layout) for layout in layouts]
        for refused in self.refused_rows:
            logger.info(
                "BrainFlow board_id=%s preset=%s does not stream %s rows %s: %s",
                self._info.board_id,
                refused.preset,
                refused.descriptor_key,
                refused.rows,
                refused.reason,
            )
        max_rate = max(
            (state.layout.sample_rate_hz for state in self._preset_streams),
            default=float(self._info.sample_rate),
        )
        self._active_poll_interval_s = (
            self._configured_poll_interval_s
            if self._configured_poll_interval_s is not None
            else default_poll_interval_s(max_rate)
        )
        self._lost_reason = None
        self._connected = True

    def disconnect(self) -> None:
        """Stop the stream, release the board session and forget the board.

        A board lost mid-stream may already be released by its transport, so releasing
        it is best effort; a board that was never lost releases normally and raises.
        """
        self.stop_stream()
        board = self._board
        if board is not None and self._connected:
            board.release_session()
        elif board is not None and self._lost_reason is not None:
            with contextlib.suppress(*_TRANSPORT_ERRORS):
                board.release_session()
        self._connected = False
        self._board = None

    def start_stream(
        self,
        callback: FrameSink,
        on_lost: LossSink | None = None,
        *,
        on_chunk: ChunkSink | None = None,
    ) -> None:
        """Begin delivering canonical frames on a background polling thread.

        Parameters
        ----------
        callback : FrameSink
            Receives every frame.
        on_lost : LossSink | None
            Called once, with the loss reason, when the board's transport fails while
            streaming. It runs on the polling thread after the adapter has marked itself
            disconnected. A failure that races a deliberate stop is still reported,
            because the transport did fail.
        on_chunk : ChunkSink | None
            Optional bench recorder hook. Receives the preset label, the raw BrainFlow
            block and its host arrival time for every block a frame is built from,
            just before that frame reaches ``callback``.

        Raises
        ------
        RuntimeError
            If called before a successful :meth:`connect`.
        _TRANSPORT_ERRORS
            Propagate a board or operating system error when starting the stream.

        Notes
        -----
        ``BrainFlowError, OSError`` — If the board's transport fails as the stream
        starts. The adapter is then lost (:attr:`lost_reason` is ``"transport_error"``);
        ``on_lost`` is not called, because the caller learns of the loss from the
        exception.
        """
        if not self._connected or self._board is None:
            raise RuntimeError("Not connected")
        try:
            if self._playback is not None:
                self._board.config_board("old_timestamps")
            self._board.start_stream()
        except _TRANSPORT_ERRORS:
            self._lost_reason = STREAM_LOST_TRANSPORT_ERROR
            self._connected = False
            raise
        self._streaming = True
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._start_polling, args=(callback, on_lost, on_chunk), daemon=True
        )
        self._thread.start()

    def stop_stream(self) -> None:
        """Stop the polling thread (waiting up to 2 s) and the board's stream.

        Called from ``on_lost`` on the polling thread itself, it does not wait for that
        thread, which is already ending.
        """
        self._stop_event.set()
        if self._thread is not None:
            if self._thread is not threading.current_thread():
                self._thread.join(timeout=2.0)
            self._thread = None
        if self._board is not None and self._streaming:
            self._board.stop_stream()
        self._streaming = False

    def _mark_lost(self, reason: str, on_lost: LossSink | None) -> None:
        """End the stream as lost, record why, and report it to ``on_lost`` once."""
        self._lost_reason = reason
        self._connected = False
        self._streaming = False
        if on_lost is not None:
            on_lost(reason)

    def _build_timestamp_extensions(
        self,
        state: _PresetStreamState,
        data: Any,
        arrival_ns: int,
    ) -> tuple[dict[str, Any], list[QualityAnnotation]]:
        """Extract hardware ``source_timestamp_ns`` and measured ``clock_drift_ns``."""
        ts_ch = state.layout.timestamp_channel
        if ts_ch is None or ts_ch >= data.shape[0]:
            return {}, []
        ts_row = data[ts_ch]
        first_s = float(ts_row[0])
        last_s = float(ts_row[-1])
        if not (
            math.isfinite(first_s) and math.isfinite(last_s) and first_s >= 0.0 and last_s >= 0.0
        ):
            return {}, [
                QualityAnnotation(
                    code="source_timestamp_invalid",
                    severity=QualitySeverity.WARNING,
                    channel_index=None,
                    detail="BrainFlow timestamp channel contained a non-finite or negative value",
                )
            ]
        src_first_ns = int(round(first_s * 1_000_000_000))
        src_last_ns = int(round(last_s * 1_000_000_000))
        quality: list[QualityAnnotation] = []
        if state.last_source_ts_ns is not None and src_last_ns < state.last_source_ts_ns:
            quality.append(
                QualityAnnotation(
                    code="source_timestamp_non_monotonic",
                    severity=QualitySeverity.WARNING,
                    channel_index=None,
                    detail="BrainFlow hardware timestamp regressed relative to previous frame",
                )
            )
        if state.anchor_source_ns is None or state.anchor_monotonic_ns is None:
            state.anchor_source_ns = src_last_ns
            state.anchor_monotonic_ns = arrival_ns
            drift_ns = 0
        else:
            drift_ns = (src_last_ns - state.anchor_source_ns) - (
                arrival_ns - state.anchor_monotonic_ns
            )
        state.last_source_ts_ns = src_last_ns
        return (
            {
                "source_timestamp_ns": src_last_ns,
                "source_timestamp_first_ns": src_first_ns,
                "arrival_monotonic_ns": arrival_ns,
                "clock_drift_ns": drift_ns,
                "timestamp_channel_index": ts_ch,
            },
            quality,
        )

    def build_frame(self, state: _PresetStreamState, data: Any, arrival_ns: int) -> SignalFrame:
        """Build the next canonical frame of one preset stream from a BrainFlow block.

        The live poll loop and recorded-session replay both build frames here, so a
        replayed block yields the same decoded content as the live one.

        Parameters
        ----------
        state : _PresetStreamState
            A preset stream of this adapter, from the live session or from
            :meth:`replay_streams`; its frame sequence advances by one.
        data : Any
            BrainFlow board block, rows by samples, with at least the preset's rows.
        arrival_ns : int
            Host monotonic receive time of the block in nanoseconds.

        Returns
        -------
        SignalFrame
            The canonical frame with hardware timestamp extensions where available.
        """
        channels = [data[ch].tolist() for ch in state.layout.row_indices]
        extensions, quality = self._build_timestamp_extensions(state, data, arrival_ns)
        # Every path that builds frames (the live stream, its chunk consumers and the bench
        # recorder, and recorded-session replay) marks the driver's placeholders the same way.
        quality.extend(not_reported_quality(state.layout, channels))
        if self._info.board_id == ATHENA:
            quality.extend(athena_quality(state.layout.channels))
        if self._info.board_id == KNIGHT_IMU:
            quality.extend(knight_motion_quality(state.layout.channels, channels))
        if self._info.board_id == AAVAA_V3:
            quality.append(
                QualityAnnotation(
                    code="gain_assumed",
                    severity=QualitySeverity.WARNING,
                    detail="BrainFlow assumes gain 12 for AAVAA V3. Check acquisition settings.",
                )
            )
        if self._info.board_id in SHIELD_RECORDINGS:
            quality.append(shield_recording_quality(self._info.board_id))
        if self._info.board_id == CROWN:
            quality.append(
                QualityAnnotation(
                    code="osc_sender_unverified",
                    severity=QualitySeverity.WARNING,
                    detail="The Crown layout does not establish which headset sent the OSC data.",
                )
            )
        if self._info.board_id == BIOLISTENER:
            quality.append(
                QualityAnnotation(
                    code="recording_provenance_unverified",
                    severity=QualitySeverity.WARNING,
                    detail="Both presets have 13 rows. Verify the file assignment, ADC gain "
                    "and enabled IMU against the recording log.",
                )
            )
        if self._info.board_id in SYNCHRONI_RECORDINGS:
            quality.extend(recording_quality(self._info.board_id))
        state.sequence += 1
        return state.factory.build(
            channels,
            ticks=arrival_ns,
            sequence=state.sequence,
            quality=quality,
            extensions=extensions,
        )

    def replay_streams(self) -> list[_PresetStreamState]:
        """Resolve fresh preset streams for this board without opening it.

        Used by recorded-session replay, which feeds recorded blocks to
        :meth:`build_frame` in their recorded order.

        Returns
        -------
        list[_PresetStreamState]
            One stream per preset, each with its frame sequence at zero.
        """
        return [self._make_preset_state(layout) for layout in self._resolve_layouts()]

    def _start_polling(
        self, callback: FrameSink, on_lost: LossSink | None, on_chunk: ChunkSink | None
    ) -> None:
        """Complete live input activation before polling or recording any samples."""
        board = self._board
        assert board is not None
        if self._playback is None and self._info.board_id in KNIGHT_BOARDS:
            try:
                if not enable_knight_inputs(board, self._stop_event):
                    return
            except _TRANSPORT_ERRORS:
                self._mark_lost(STREAM_LOST_TRANSPORT_ERROR, on_lost)
                return
        with contextlib.ExitStack() as stack:
            self._poll_loop(callback, on_lost, on_chunk, PlaybackMarkers(stack))

    def _poll_loop(
        self,
        callback: FrameSink,
        on_lost: LossSink | None,
        on_chunk: ChunkSink | None,
        markers: PlaybackMarkers,
    ) -> None:
        """Poll board presets and forward arriving samples until the stop event is set."""
        board = self._board
        assert board is not None
        streams = list(self._preset_streams)
        marker_rows: dict[int, int] = {}
        poll_s = self._active_poll_interval_s
        while not self._stop_event.is_set():
            for state in streams:
                try:
                    data = (
                        board.get_board_data()
                        if state.layout.preset == 0
                        else board.get_board_data(preset=state.layout.preset)
                    )
                    if self._playback is not None:
                        preset = state.layout.preset
                        if preset not in marker_rows:
                            marker_rows[preset] = BoardShim.get_marker_channel(
                                self._info.board_id, preset
                            )
                        markers.restore(
                            preset, self._playback.files[preset], marker_rows[preset], data
                        )
                except _TRANSPORT_ERRORS:
                    self._mark_lost(STREAM_LOST_TRANSPORT_ERROR, on_lost)
                    return
                self.deliver_block(state, data, callback, on_chunk=on_chunk)
            self._stop_event.wait(poll_s)

    def deliver_block(
        self,
        state: _PresetStreamState,
        data: Any,
        callback: FrameSink,
        *,
        on_chunk: ChunkSink | None = None,
    ) -> None:
        """Deliver one board block to the raw recorder and the frame consumer.

        Empty polls have no effect. A block missing a required row is counted
        and dropped before either consumer sees it. Decode before handing off
        the mutable array so its reuse cannot change the frame or its timing.

        Parameters
        ----------
        state : _PresetStreamState
            Stream for the block's preset, processed serially in arrival order.
        data : Any
            BrainFlow rows by samples, after playback marker restoration.
        callback : FrameSink
            Receives the decoded frame after the optional recorder returns.
        on_chunk : ChunkSink | None
            Receives the preset label, raw array and host arrival time.
        """
        if data.ndim != 2 or data.shape[1] == 0:
            return
        last_row = max(state.layout.row_indices)
        if data.shape[0] <= last_row:
            self._short_frame_drops += 1
            logger.warning(
                "Dropped short BrainFlow frame on %s preset=%s: rows=%s required>%s",
                state.stream_id,
                state.layout.preset_label,
                data.shape[0],
                last_row,
            )
            return
        self._samples_received += data.shape[1]
        arrival_ns = time.monotonic_ns()
        frame = self.build_frame(state, data, arrival_ns)
        if on_chunk is not None:
            on_chunk(state.layout.preset_label, data, arrival_ns)
        callback(frame)

    def _fallback_preset_streams(self) -> list[_PresetStreamState]:
        """Build a default EEG-only preset stream from catalogue metadata before connect()."""
        layout = self._fallback_layout()
        return [] if layout is None else [self._make_preset_state(layout)]

    def _fallback_layout(self) -> BrainFlowPresetLayout | None:
        """Return the catalogue's EEG rows as a default-preset layout, if it records any."""
        # A generic eight-row layout cannot distinguish Notion from Crown.
        if isinstance(self._info, RecordedBoard):
            return None
        if self._info.board_id == CROWN or self._info.board_id in _NO_GENERIC_FALLBACK:
            return None
        if not self._info.eeg_channels or self._info.sample_rate <= 0:
            return None
        sites = fixed_montage_sites(self._info.board_id, list(self._info.eeg_channels))
        return BrainFlowPresetLayout(
            preset=0,
            preset_label="default",
            sample_rate_hz=float(self._info.sample_rate),
            row_indices=tuple(self._info.eeg_channels),
            channels=tuple(
                SignalChannel(
                    channel_id=f"eeg.channel.{ch}",
                    measure_id="eeg.potential",
                    unit_ucum="uV",
                    body_site=sites.get(ch),
                )
                for ch in self._info.eeg_channels
            ),
            modalities=("eeg",),
            timestamp_channel=None,
        )

    def _resolve_layouts(
        self, presets: Collection[int] | None = None, *, live: bool = False
    ) -> list[BrainFlowPresetLayout]:
        """Resolve dynamic BrainFlow multi-modal presets, falling back to catalogue EEG rows.

        A replay requires a matching layout for every supplied file.

        Parameters
        ----------
        presets : Collection[int] | None
            Restrict live connections to presets enabled at startup.
        live : bool
            Apply startup restrictions only when opening a physical connection.

        Returns
        -------
        list[BrainFlowPresetLayout]
            Resolved board layouts used for acquisition.

        Raises
        ------
        RequestRefusal
            The recording needs another BrainFlow release or lacks an audited preset layout.
        BrainFlowVersionUnauditedError
            If the board's units were audited against another BrainFlow release. This is
            checked before the catalogue fallback, which would otherwise stream its EEG rows.
        """
        if isinstance(self._info, RecordedBoard):
            if self._installed_version != AUDITED_BRAINFLOW_VERSION:
                raise RequestRefusal(
                    f"Recording units were audited against BrainFlow {AUDITED_BRAINFLOW_VERSION}"
                )
        elif self._info.board_id in CATALOGUED_ROW_CITATIONS:
            installed = self._installed_version
            if installed != AUDITED_BRAINFLOW_VERSION:
                raise BrainFlowVersionUnauditedError(
                    self._info, installed, AUDITED_BRAINFLOW_VERSION
                )
        layouts = describe_brainflow_presets(
            self._info.board_id,
            fallback_rate_hz=float(self._info.sample_rate),
            presets=presets if self._playback is None else set(self._playback.files),
            installed_version=self._installed_version,
            exg_montage=self._exg_montage,
            live=live,
        )
        if self._playback is not None:
            if {layout.preset for layout in layouts} != self._playback.files.keys():
                raise RequestRefusal("The recording includes an unavailable preset")
            return layouts
        if layouts:
            return layouts
        fallback = self._fallback_layout()
        return [] if fallback is None else [fallback]

    def _make_preset_state(self, layout: BrainFlowPresetLayout) -> _PresetStreamState:
        """Build a stream identity and frame factory for one board preset."""
        stream_id = (
            self.stream_id if layout.preset == 0 else f"{self.stream_id}:{layout.preset_label}"
        )
        content = "eeg" if layout.modalities == ("eeg",) else "multimodal"
        replay = self._playback is not None
        # A replay is simulated on every path: its source kind, its flag and its clock.
        source_kind = f"brainflow.playback.{content}" if replay else f"brainflow.{content}"
        factory = SignalFrameFactory(
            stream_id=stream_id,
            source_id=self.stream_id,
            source_kind=source_kind,
            channels=layout.channels,
            sample_rate_hz=layout.sample_rate_hz,
            epoch_id=f"brainflow-session-{self._session}-{layout.preset_label}-{uuid4().hex}",
            simulated=replay or self._info.board_id == SYNTHETIC_BOARD_ID,
            model=RECORDING_BOARDS.get(self._info.board_id, self._info).display_name,
        )
        return _PresetStreamState(layout=layout, stream_id=stream_id, factory=factory)
