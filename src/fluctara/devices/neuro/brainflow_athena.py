# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Muse S Athena recording layouts
"""Distinguish Athena packet widths from the fixed storage rows in BrainFlow files."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from fluctara.contracts.frames import QualityAnnotation, QualitySeverity
from fluctara.devices.frames import SignalChannel

ATHENA = 67
ATHENA_SITES = ("TP9", "AF7", "AF8", "TP10")
ATHENA_EEG_ROWS = (1, 2, 3, 4)

# Muse S Athena technical specifications checked 2026-12-26.
# https://choosemuse.com/products/muse-s-athena
# BrainFlow 5.24.0 (915009af) muse/muse_athena.cpp:38-58,766-876.
# The player returns already scaled motion. Never reapply the signed gyro factor.
ATHENA_ROWS = {
    0: (
        ("eeg_channels", "eeg", "eeg.potential", "uV"),
        ("other_channels", "exg_aux", "exg.auxiliary", "uV"),
    ),
    1: (
        ("accel_channels", "accel", "imu.acceleration", "g"),
        ("gyro_channels", "gyro", "imu.angular_velocity", "deg/s"),
    ),
    2: (("optical_channels", "optical", "optical.count", "1"),),
}


def matches_athena(preset: int, descriptor: Mapping[str, Any]) -> bool:
    """Require the full Athena layout before attaching electrode sites or motion units."""
    expected: dict[str, object] = {"package_num_channel": 0}
    if preset == 0:
        expected.update(
            name="MuseAthena",
            sampling_rate=256,
            num_rows=11,
            eeg_channels=list(ATHENA_EEG_ROWS),
            eeg_names=",".join(ATHENA_SITES),
            other_channels=[5, 6, 7, 8],
            timestamp_channel=9,
            marker_channel=10,
        )
    elif preset == 1:
        expected.update(
            name="MuseAthenaAux",
            sampling_rate=52,
            num_rows=9,
            accel_channels=[1, 2, 3],
            gyro_channels=[4, 5, 6],
            timestamp_channel=7,
            marker_channel=8,
        )
    elif preset == 2:
        expected.update(
            name="MuseAthenaAnc",
            sampling_rate=64,
            num_rows=20,
            optical_channels=list(range(1, 17)),
            battery_channel=17,
            timestamp_channel=18,
            marker_channel=19,
        )
    else:
        return False
    return descriptor == expected


def athena_quality(channels: Sequence[SignalChannel]) -> list[QualityAnnotation]:
    """Warn only on rows that shorter packets may leave at the driver's initial zero."""
    notes = []
    for index, channel in enumerate(channels):
        if channel.measure_id == "exg.auxiliary":
            code = "auxiliary_width_unknown"
            detail = "Four-input packets leave this row at zero. Check the acquisition log."
        elif channel.measure_id == "optical.count" and index >= 4:
            code = "optical_width_unknown"
            detail = "Optical packets carry 4, 8 or 16 counts. A zero may be padding."
        else:
            continue
        notes.append(
            QualityAnnotation(
                code=code, severity=QualitySeverity.WARNING, channel_index=index, detail=detail
            )
        )
    return notes
