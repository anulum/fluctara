# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Neurosity OSC headset layouts
"""Identify equal-width Neurosity layouts independently of the OSC sender."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

# BrainFlow 5.24.0, checked 2026-12-26. The three devices share rows 1 to 8.
# https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp#L327-L347
# https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp#L463-L473
CROWN = 23
NOTION_SITES = MappingProxyType(
    {
        13: ("CP6", "F6", "C4", "CP4", "CP3", "F5", "C3", "CP5"),
        14: ("CP5", "F5", "C3", "CP3", "CP6", "F6", "C4", "CP4"),
    }
)
CROWN_SITES = ("CP3", "C3", "F5", "PO3", "PO4", "F6", "C4", "CP4")
OSC_ROWS = tuple(range(1, 9))


def matches_crown(preset: int, descriptor: Mapping[str, Any]) -> bool:
    """Require the audited Crown descriptor before using Crown units and body sites."""
    return preset == 0 and descriptor == {
        "name": "CrownOSC",
        "num_rows": 12,
        "sampling_rate": 256,
        "eeg_names": ",".join(CROWN_SITES),
        "eeg_channels": list(OSC_ROWS),
        "package_num_channel": 0,
        "other_channels": [9],
        "timestamp_channel": 10,
        "marker_channel": 11,
    }
