# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mentalab Explore Bluetooth preset definitions
"""Mentalab legacy packet units at the BrainFlow boundary.

Only classic Bluetooth packets decoded by Explore in BrainFlow 5.24.0
are described here. The status word of the ExG packet and the light
sensor both use other_channels, on different presets.
"""

import re
from types import MappingProxyType
from typing import Final

from fluctara.refusals import RequestRefusal

EXPLORE_BOARDS: Final = frozenset({44, 45, 54, 55})
EXPLORE_RATES: Final = (("default", 250), ("auxiliary", 20), ("ancillary", 1))

# BrainFlow keeps the driver's milli-units. Use UCUM m[g] for milli-gravity
# (mg denotes mass), and a numeric multiplier for the non-metric degree.
EXPLORE_MODALITIES: Final = MappingProxyType(
    {
        0: (("eeg_channels", "eeg", "eeg.potential", "uV"),),
        1: (
            ("accel_channels", "accel", "imu.acceleration", "m[g]"),
            ("gyro_channels", "gyro", "imu.angular_velocity", "10*-3.deg/s"),
            ("magnetometer_channels", "magnetometer", "imu.magnetic_flux_density", "mG"),
        ),
        2: (
            ("temperature_channels", "device_temperature", "device.temperature", "Cel"),
            ("other_channels", "light", "ambient.illuminance", "lx"),
        ),
    }
)

_MOTION = (
    "Mentalab ExplorePy 46c56c03809157c622c15e7376b4757d2ee9e260 src/explorepy/packet.py:280-287"
)
_ENVIRONMENT = (
    "Mentalab explorematlab fcb21c54ab12c6122c92adaa5fb5b3db867da43b "
    "api/parser/parseBtPacket.m:15-19,53-63"
)
EXPLORE_SOURCES: Final = MappingProxyType(
    {
        "eeg_channels": "307-330,398-460 (signed counts * Vref[V] * 1e6 / 8388607 / 6)",
        "accel_channels": f"362-379 (0.061 milli-g per count), {_MOTION}",
        "gyro_channels": f"380-383 (8.750 millidegrees/s per count), {_MOTION}",
        "magnetometer_channels": f"384-391 (1.52 mGauss per count, X inverted), {_MOTION}",
        "temperature_channels": f"479-486 (device temperature byte), {_ENVIRONMENT}",
        "other_channels": f"488-490 (ambient lux, ADC times 1000 / 4095), {_ENVIRONMENT}",
    }
)


_PAIRED_ADDRESS = re.compile(r"(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}")


def validate_explore_transport(serial_port: str | None, mac_address: str | None) -> None:
    """Require a specific paired unit before the driver can discover one by name.

    Parameters
    ----------
    serial_port : str | None
        Unsupported serial selector supplied by the caller.
    mac_address : str | None
        Address of the selected classic Bluetooth device.

    Raises
    ------
    RequestRefusal
        The request selects a serial transport or fails to identify a paired address.
    """
    if serial_port:
        raise RequestRefusal("Mentalab Explore uses classic Bluetooth, not a serial port")
    if not mac_address or not _PAIRED_ADDRESS.fullmatch(mac_address):
        raise RequestRefusal("Mentalab Explore requires a paired Bluetooth MAC address")
