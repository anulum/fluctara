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
AAVAA_V3 = 53
RECORDING_BOARDS = MappingProxyType(
    {
        3: RecordedBoard(3, "Galea", 250),
        4: RecordedBoard(4, "GanglionWifi", 1600),
        **{
            board: RecordedBoard(board, name, rate)
            for board, (name, _, rate) in SHIELD_RECORDINGS.items()
        },
        AAVAA_V3: RecordedBoard(AAVAA_V3, "AAVAA V3", 50),
        BIOLISTENER: RecordedBoard(BIOLISTENER, "BioListener", 500),
        67: RecordedBoard(67, "MuseAthena", 256),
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
