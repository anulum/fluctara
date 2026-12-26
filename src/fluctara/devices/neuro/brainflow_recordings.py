# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Identity of BrainFlow recordings outside the catalogue
"""Keep recording metadata independent of device types and live transports."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from fluctara.devices.neuro.brainflow_athena import ATHENA
from fluctara.devices.neuro.brainflow_biolistener import BIOLISTENER
from fluctara.devices.neuro.brainflow_wifi_recordings import SHIELD_RECORDINGS


@dataclass(frozen=True)
class RecordedBoard:
    """Identify the recorded board without creating a catalogue or hardware path."""

    board_id: int
    display_name: str
    sample_rate: int


# Default preset names and frequencies verified 2026-12-26 in BrainFlow 5.24.0.
# https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp
GALEA = 3
AAVAA_V3 = 53
RECORDING_BOARDS = MappingProxyType(
    {
        GALEA: RecordedBoard(GALEA, "Galea", 250),
        4: RecordedBoard(4, "GanglionWifi", 1600),
        **{
            board: RecordedBoard(board, name, rate)
            for board, (name, _, rate) in SHIELD_RECORDINGS.items()
        },
        AAVAA_V3: RecordedBoard(AAVAA_V3, "AAVAA V3", 50),
        BIOLISTENER: RecordedBoard(BIOLISTENER, "BioListener", 500),
        ATHENA: RecordedBoard(ATHENA, "MuseAthena", 256),
    }
)


def matches_aavaa(preset: int, descriptor: Mapping[str, Any]) -> bool:
    """Check AAVAA V3 row aliases, ear order and the host clock before applying units."""
    inputs = list(range(1, 9))
    return preset == 0 and descriptor == {
        "name": "AAVAA V3",
        "sampling_rate": 50,
        "num_rows": 17,
        "package_num_channel": 0,
        "eeg_channels": inputs,
        "emg_channels": inputs,
        "ecg_channels": inputs,
        "eog_channels": inputs,
        "eeg_names": "L1,L2,L3,L4,R1,R2,R3,R4",
        "rotation_channels": [9, 10, 11],
        "battery_channel": 12,
        "other_channels": [13, 14],
        "timestamp_channel": 15,
        "marker_channel": 16,
    }


# BrainFlow 5.24.0 openbci/galea.cpp:478-505 stores voltage and calculated
# conductance in the same key. Only the first row is a voltage in volts.
GALEA_AUXILIARY = (
    ("eda_voltage", "eda_voltage", "electrodermal.voltage", "V"),
    ("ppg_channels", "ppg", "ppg.optical", "1"),
)


def matches_galea(preset: int, descriptor: Mapping[str, Any]) -> bool:
    """Verify both Galea layouts before distinguishing voltage, conductance and LED order."""
    if preset == 0:
        return descriptor == {
            "name": "Galea",
            "sampling_rate": 250,
            "num_rows": 29,
            "package_num_channel": 0,
            "eeg_channels": list(range(9, 25)),
            "eeg_names": "F1,F2,C3,C4,P3,P4,O1,O2,Cz,Pz,X1,X2,X3,X4,X5,X6",
            "emg_channels": [1, 2, 3, 4, 7, 8],
            "eog_channels": [5, 6],
            "other_channels": [25, 26],
            "timestamp_channel": 27,
            "marker_channel": 28,
        }
    return preset == 1 and descriptor == {
        "name": "GaleaAuxiliary",
        "sampling_rate": 50,
        "num_rows": 20,
        "package_num_channel": 0,
        "eda_channels": [1, 2],
        "ppg_channels": [3, 4],
        "temperature_channels": [5],
        "battery_channel": 6,
        "accel_channels": [7, 8, 9],
        "gyro_channels": [10, 11, 12],
        "magnetometer_channels": [13, 14, 15],
        "other_channels": [16, 17],
        "timestamp_channel": 18,
        "marker_channel": 19,
    }
