# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — BioListener recording presets
"""Distinguish the two equal-width BioListener descriptors before assigning units."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

BIOLISTENER = 64

# Checked 2026-12-26. The default build enables the MPU6050.
# https://github.com/serhii-matsyshyn/biolistener_firmware/blob/564c534d69f7e49e0b172bb5e5d0800ebca54ca9/platformio.ini
IMU_SOURCE = (
    "BioListener firmware 564c534d69f7e49e0b172bb5e5d0800ebca54ca9 src/main.cpp:204-215 "
    "packs Adafruit MPU6050 2.2.6 Adafruit_MPU6050.cpp:656,727,738-751 sensor events. "
    "BrainFlow 5.24.0 (915009af) biolistener/biolistener.cpp:387-395 restores floats."
)
AUXILIARY_ROWS = (
    ("accel_channels", "accel", "imu.acceleration", "m/s2"),
    ("gyro_channels", "gyro", "imu.angular_velocity", "rad/s"),
    ("temperature_channels", "device_temperature", "device.temperature", "Cel"),
)


def matches_biolistener(preset: int, descriptor: Mapping[str, Any]) -> bool:
    """Require the named preset's clock, reserved rows and signal assignments."""
    expected: dict[str, object] = {
        "name": "BioListener",
        "package_num_channel": 0,
        "other_channels": [9, 10],
        "timestamp_channel": 11,
        "marker_channel": 12,
        "num_rows": 13,
    }
    if preset == 0:
        expected["sampling_rate"] = 500
        for key in ("eeg_channels", "ecg_channels", "emg_channels", "eog_channels"):
            expected[key] = list(range(1, 9))
    elif preset == 1:
        expected.update(
            sampling_rate=50,
            accel_channels=[1, 2, 3],
            gyro_channels=[4, 5, 6],
            temperature_channels=[7],
            battery_channel=8,
        )
    else:
        return False
    return descriptor == expected
