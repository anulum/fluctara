# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BrainFlow WiFi shield recordings
"""Describe the stored Cyton, Daisy and NTL rows without starting a WiFi transport."""

from __future__ import annotations

from collections.abc import Mapping
from types import MappingProxyType
from typing import Any

from fluctara.contracts.frames import QualityAnnotation, QualitySeverity

# BrainFlow 5.24.0, checked 2026-12-26. The adapter cites the scaling separately.
# https://github.com/brainflow-dev/brainflow/blob/915009afb0a0ea41095dc9cf90e28a99bef8c38f/src/board_controller/brainflow_boards.cpp
CYTON_WIFI = 5
DAISY_WIFI = 6
NTL_WIFI = 50
SHIELD_RECORDINGS = MappingProxyType(
    {
        CYTON_WIFI: ("CytonWifi", 8, 1000),
        DAISY_WIFI: ("CytonDaisyWifi", 16, 1000),
        NTL_WIFI: ("NtlWifi", 8, 250),
    }
)


def matches_shield_recording(board: int, preset: int, descriptor: Mapping[str, Any]) -> bool:
    """Check all row positions, including the NTL byte before its clock."""
    name, count, rate = SHIELD_RECORDINGS[board]
    clock = count + 14 + int(board == NTL_WIFI)
    shared = list(range(1, count + 1))
    expected: dict[str, object] = {
        "name": name,
        "sampling_rate": rate,
        "num_rows": clock + 2,
        "package_num_channel": 0,
        "eeg_channels": shared,
        "ecg_channels": shared,
        "emg_channels": shared,
        "eog_channels": shared,
        "accel_channels": list(range(count + 1, count + 4)),
        "other_channels": list(range(count + 4, count + 11)),
        "analog_channels": list(range(count + 11, count + 14)),
        "timestamp_channel": clock,
        "marker_channel": clock + 1,
    }
    if board == NTL_WIFI:
        expected.update(battery_channel=22, eeg_names="Fp1,Fp2,C3,C4,P7,P8,O1,O2")
    return preset == 0 and descriptor == expected


def shield_recording_quality(board: int) -> QualityAnnotation:
    """Report what a stored block cannot establish about gain or motion updates."""
    if board == NTL_WIFI:
        return QualityAnnotation(
            code="gain_assumed",
            severity=QualitySeverity.WARNING,
            detail="BrainFlow assumes NTL gain 24. Check the acquisition settings.",
        )
    return QualityAnnotation(
        code="accel_freshness_unverified",
        severity=QualitySeverity.WARNING,
        detail="BrainFlow may repeat acceleration values between WiFi motion updates.",
    )
