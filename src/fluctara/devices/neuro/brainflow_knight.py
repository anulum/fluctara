# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — NeuroPawn Knight transport and channel selection
"""Serial startup and packet layout of the two NeuroPawn Knight variants."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from threading import Event
from typing import TYPE_CHECKING, Final

from fluctara.contracts.frames import QualityAnnotation, QualitySeverity
from fluctara.refusals import RequestRefusal

if TYPE_CHECKING:
    from brainflow.board_shim import BoardShim

    from fluctara.devices.frames import SignalChannel

KNIGHT_BOARDS: Final = frozenset({57, 66})
KNIGHT_IMU: Final = 66
_RESET_S: Final = 2.0
_SETTLE_S: Final = 1.0
KNIGHT_STARTUP_S: Final = _RESET_S + 8 * _SETTLE_S
KNIGHT_AXES: Final = (
    ("accel_channels", "accel", "imu.acceleration", "m/s2"),
    ("gyro_channels", "gyro", "imu.angular_velocity", "rad/s"),
    ("magnetometer_channels", "magnetometer", "imu.magnetic_flux_density", "uT"),
)


def validate_knight_transport(serial_port: str | None, mac_address: str | None) -> None:
    """Require the port of the operator-selected USB recorder.

    Parameters
    ----------
    serial_port : str | None
        Local port, for example COM3.
    mac_address : str | None
        Bluetooth selector, unsupported by the Knight serial driver.

    Raises
    ------
    RequestRefusal
        The connection lacks a serial port or supplies a Bluetooth address.
    """
    if not serial_port or not serial_port.strip():
        raise RequestRefusal("NeuroPawn Knight requires the USB serial port")
    if mac_address:
        raise RequestRefusal("NeuroPawn Knight does not use Bluetooth")


def knight_motion_rows(descriptor: Mapping[str, object]) -> dict[str, list[int]]:
    """Separate inertial axes from the two lead-off bytes on the IMU model.

    Parameters
    ----------
    descriptor : Mapping[str, object]
        Default preset of BrainFlow board 66.

    Returns
    -------
    dict[str, list[int]]
        The three rows of each sensor, in x, y, z order.

    Raises
    ------
    RequestRefusal
        The installed layout differs from the published packet format.
    """
    # BrainFlow 915009af neuropawn/knight_imu.cpp:96-112. The first two
    # other_channels are electrode status words on both models.
    if descriptor.get("other_channels") != list(range(9, 20)):
        raise RequestRefusal("Unexpected NeuroPawn Knight IMU row layout")
    return {
        "accel_channels": [11, 12, 13],
        "gyro_channels": [14, 15, 16],
        "magnetometer_channels": [17, 18, 19],
    }


def enable_knight_inputs(board: BoardShim, stop: Event) -> bool:
    """Enable eight gain-12 inputs on the polling thread and discard setup data.

    Parameters
    ----------
    board : BoardShim
        Already streaming serial board. Never a playback board.
    stop : Event
        Cancels startup on disconnection or account withdrawal.

    Returns
    -------
    bool
        Whether startup finished before cancellation. A successful write cannot
        confirm electrode contact, gain or physical sampling cadence.
    """
    # https://docs.neuropawn.tech/knight-board/command-set/
    # The board streams before any inputs are enabled. Do not change RLD routing.
    if stop.wait(_RESET_S):
        return False
    for channel in range(1, 9):
        board.config_board(f"chon_{channel}_12")
        if stop.wait(_SETTLE_S):
            return False
    board.get_board_data()
    return True


def knight_motion_quality(
    descriptors: Sequence[SignalChannel], channels: Sequence[Sequence[int | float]]
) -> list[QualityAnnotation]:
    """Flag complete zero motion vectors without suppressing individual stationary axes.

    Parameters
    ----------
    descriptors : Sequence[SignalChannel]
        Active preset descriptors, in frame order.
    channels : Sequence[Sequence[int | float]]
        Unmodified, channel-major samples.

    Returns
    -------
    list[QualityAnnotation]
        Warnings for affected inertial channels. The raw samples remain in the frame.
    """
    axes = [i for i, desc in enumerate(descriptors) if desc.measure_id.startswith("imu.")]
    if len(axes) != 9:
        return []
    missing = sum(not any(vector) for vector in zip(*(channels[i] for i in axes), strict=True))
    if not missing:
        return []
    return [
        QualityAnnotation(
            code="not_reported",
            severity=QualitySeverity.WARNING,
            channel_index=i,
            detail=f"{missing} all-zero Knight IMU vectors may indicate an absent sensor",
        )
        for i in axes
    ]
