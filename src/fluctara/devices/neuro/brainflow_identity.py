# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BrainFlow hardware descriptor identities
"""Check a descriptor against the pinned hardware profiles without loading native code."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType

# BrainFlow 5.24.0 BoardShim.get_board_descr, checked against every hardware preset.
# https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp
# (board, preset) -> (SDK name, rows, Hz). Names alone do not distinguish
# the two Ganglion transports or the three presets on each Explore board.
_HARDWARE = MappingProxyType(
    {
        (0, 0): ("Cyton", 24, 250),
        (1, 0): ("Ganglion", 15, 200),
        (2, 0): ("CytonDaisy", 32, 125),
        (3, 0): ("Galea", 29, 250),
        (3, 1): ("GaleaAuxiliary", 20, 50),
        (4, 0): ("GanglionWifi", 25, 1600),
        (5, 0): ("CytonWifi", 24, 1000),
        (6, 0): ("CytonDaisyWifi", 32, 1000),
        (7, 0): ("BrainBit", 12, 250),
        (8, 0): ("Unicorn", 19, 250),
        (9, 0): ("CallibriEEG", 4, 250),
        (10, 0): ("CallibriEMG", 4, 1000),
        (11, 0): ("CallibriECG", 4, 125),
        (13, 0): ("NotionOSC1", 12, 250),
        (14, 0): ("NotionOSC2", 12, 250),
        (16, 0): ("GforcePro", 11, 500),
        (17, 0): ("FreeEEG32", 35, 512),
        (18, 0): ("BrainBitBLED", 8, 250),
        (19, 0): ("GforceDual", 5, 500),
        (21, 0): ("MuseSBLED", 8, 256),
        (21, 1): ("MuseSBLEDAux", 9, 52),
        (21, 2): ("MuseSBLEDAnc", 6, 64),
        (22, 0): ("Muse2BLED", 8, 256),
        (22, 1): ("Muse2BLEDAux", 9, 52),
        (22, 2): ("Muse2BLEDAnc", 6, 64),
        (23, 0): ("CrownOSC", 12, 256),
        (24, 0): ("AntNeuroEE410", 14, 2000),
        (25, 0): ("AntNeuroEE411", 14, 2000),
        (26, 0): ("AntNeuroEE430", 14, 512),
        (27, 0): ("AntNeuroEE211", 70, 2000),
        (28, 0): ("AntNeuroEE212", 38, 2000),
        (29, 0): ("AntNeuroEE213", 22, 2000),
        (30, 0): ("AntNeuroEE214", 62, 2000),
        (31, 0): ("AntNeuroEE215", 94, 2000),
        (32, 0): ("AntNeuroEE221", 22, 16000),
        (33, 0): ("AntNeuroEE222", 38, 16000),
        (34, 0): ("AntNeuroEE223", 62, 16000),
        (35, 0): ("AntNeuroEE224", 70, 16000),
        (36, 0): ("AntNeuroEE225", 94, 16000),
        (37, 0): ("Enophone", 7, 250),
        (38, 0): ("Muse2", 8, 256),
        (38, 1): ("Muse2Aux", 9, 52),
        (38, 2): ("Muse2Anc", 6, 64),
        (39, 0): ("MuseS", 8, 256),
        (39, 1): ("MuseSAux", 9, 52),
        (39, 2): ("MuseSAnc", 6, 64),
        (40, 0): ("BrainAlive", 17, 250),
        (41, 0): ("Muse2016", 7, 256),
        (41, 1): ("Muse2016Aux", 9, 52),
        (42, 0): ("Muse2016BLED", 7, 256),
        (42, 1): ("Muse2016BLEDAux", 9, 52),
        (44, 0): ("Explore4Channels", 8, 250),
        (44, 1): ("Explore4Channels", 12, 20),
        (44, 2): ("Explore4Channels", 6, 1),
        (45, 0): ("Explore8Channels", 12, 250),
        (45, 1): ("Explore8Channels", 12, 20),
        (45, 2): ("Explore8Channels", 6, 1),
        (46, 0): ("Ganglion", 15, 200),
        (47, 0): ("Emotibit", 12, 25),
        (47, 1): ("Emotibit", 6, 25),
        (47, 2): ("Emotibit", 8, 15),
        (50, 0): ("NtlWifi", 25, 250),
        (51, 0): ("AntNeuroEE511", 34, 4096),
        (52, 0): ("FreeEEG128", 131, 256),
        (53, 0): ("AAVAA V3", 17, 50),
        (54, 0): ("ExplorePlus8Channels", 12, 250),
        (54, 1): ("ExplorePlus8Channels", 12, 20),
        (54, 2): ("ExplorePlus8Channels", 6, 1),
        (55, 0): ("ExplorePlus32Channels", 36, 250),
        (55, 1): ("ExplorePlus32Channels", 12, 20),
        (55, 2): ("ExplorePlus32Channels", 6, 1),
        (56, 0): ("PIEEG", 11, 250),
        (57, 0): ("Knight", 13, 125),
        (58, 0): ("Sync-Trio", 6, 250),
        (59, 0): ("Sync-Octo", 11, 250),
        (60, 0): ("OB5000MAX", 11, 250),
        (61, 0): ("Sync-Neo", 11, 250),
        (62, 0): ("Sync-Uno", 4, 250),
        (63, 0): ("OB3000", 27, 500),
        (64, 0): ("BioListener", 13, 500),
        (64, 1): ("BioListener", 13, 50),
        (65, 0): ("IronBCI32", 35, 512),
        (66, 0): ("KnightIMU", 22, 125),
        (67, 0): ("MuseAthena", 11, 256),
        (67, 1): ("MuseAthenaAux", 9, 52),
        (67, 2): ("MuseAthenaAnc", 20, 64),
        (68, 0): ("Shimmer3", 20, 512),
    }
)
PINNED_HARDWARE_IDS = frozenset(board for board, _ in _HARDWARE)
_HARDWARE_NAMES = frozenset(name.casefold() for name, _, _ in _HARDWARE.values())


def matches_identity(board_id: int | None, preset: int, descriptor: Mapping[str, object]) -> bool:
    """Check the pinned board and preset before selecting a table of units.

    A custom or anonymous source may use the generic table unless it
    carries a known hardware name. Never infer a board ID from that name.
    """
    if type(preset) is not int or (board_id is not None and type(board_id) is not int):
        return False
    name = descriptor.get("name")
    if board_id is None or board_id not in PINNED_HARDWARE_IDS:
        return name is None or (
            isinstance(name, str) and name.strip().casefold() not in _HARDWARE_NAMES
        )
    return _HARDWARE.get((board_id, preset)) == (
        name,
        descriptor.get("num_rows"),
        descriptor.get("sampling_rate"),
    )
