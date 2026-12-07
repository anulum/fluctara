# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Movella DOT 9-DoF BLE IMU GATT Payload Decoder
"""Movella DOT BLE Complete Quaternion + Free Acceleration GATT payload parser.

Decodes 32–40 byte little-endian ``<Ifffffff`` packets (uint32 microsecond
timestamp at offset 0, unit orientation quaternion ``(w, x, y, z)`` at offset
4, and 3-axis free acceleration in ``m/s²`` at offset 20) and computes
gimbal-safe ZYX Tait–Bryan Euler angles.

References
----------
- Movella DOT BLE Services Specification & open BLE server reference
  ``xsens/xsens_dot_server`` (commit ``364d521a``, ``bleHandler.js``): defines
  the Measurement Service UUID ``15172000-4947-11e9-8646-d663bd873d93``,
  Medium-Payload Characteristic ``15172003-4947-11e9-8646-d663bd873d93``, and
  Complete Quaternion binary payload layout.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass

MOVELLA_MEASUREMENT_SERVICE_UUID = "15172000-4947-11e9-8646-d663bd873d93"
"""Movella DOT BLE Measurement Service UUID."""

MOVELLA_MEDIUM_PAYLOAD_CHAR_UUID = "15172003-4947-11e9-8646-d663bd873d93"
"""Movella DOT BLE Medium-Payload Characteristic UUID (Complete Quaternion mode)."""

MIN_MOVELLA_PAYLOAD_BYTES = 32
"""Minimum byte length of a Complete Quaternion + Free Acceleration notification."""

MAX_MOVELLA_PAYLOAD_BYTES = 40
"""Maximum permitted byte length of a Movella DOT medium-payload notification."""


@dataclass(frozen=True)
class MovellaDotProfile:
    """Reference descriptor for the Movella DOT 9-DoF wearable IMU."""

    profile_id: str = "movella_dot_9dof"
    display_name: str = "Movella DOT 9-DoF Wearable IMU"
    nominal_rate_hz: float = 60.0
    transport: str = "ble_gatt_local"
    service_uuid: str = MOVELLA_MEASUREMENT_SERVICE_UUID
    characteristic_uuid: str = MOVELLA_MEDIUM_PAYLOAD_CHAR_UUID
    qualification_status: str = "ADAPTER_IMPLEMENTED_UNQUALIFIED"


MOVELLA_DOT_PROFILE = MovellaDotProfile()
"""Hardware reference descriptor for Movella DOT BLE IMU streaming."""


@dataclass(frozen=True)
class MovellaDotSample:
    """Decoded 9-DoF orientation quaternion, free acceleration, and Euler angles.

    Attributes
    ----------
    timestamp_us : int
        Device microsecond timestamp.
    quat_w : float
        Normalised quaternion scalar component ``w``.
    quat_x : float
        Normalised quaternion ``x`` component.
    quat_y : float
        Normalised quaternion ``y`` component.
    quat_z : float
        Normalised quaternion ``z`` component.
    free_accel_m_s2 : tuple[float, float, float]
        Gravity-compensated linear acceleration ``(ax, ay, az)`` in ``m/s²``.
    roll_deg : float
        Tait–Bryan ZYX roll angle in degrees.
    pitch_deg : float
        Tait–Bryan ZYX pitch angle in degrees within ``[−90.0, 90.0]``.
    yaw_deg : float
        Tait–Bryan ZYX yaw angle in degrees.
    """

    timestamp_us: int
    quat_w: float
    quat_x: float
    quat_y: float
    quat_z: float
    free_accel_m_s2: tuple[float, float, float]
    roll_deg: float
    pitch_deg: float
    yaw_deg: float


def parse_movella_dot_payload(payload: bytes | bytearray) -> MovellaDotSample:
    """Decode one Movella DOT Complete Quaternion BLE GATT notification payload.

    Parameters
    ----------
    payload : bytes | bytearray
        Raw BLE notification bytes (32–40 bytes, little-endian ``<Ifffffff``).

    Returns
    -------
    MovellaDotSample
        Normalised unit quaternion, free acceleration, and ZYX Euler angles.

    Raises
    ------
    ValueError
        When ``payload`` length is outside ``[32, 40]`` bytes, any float is
        non-finite, or the raw quaternion norm lies outside ``[0.85, 1.15]``.
    """
    if not (MIN_MOVELLA_PAYLOAD_BYTES <= len(payload) <= MAX_MOVELLA_PAYLOAD_BYTES):
        raise ValueError("Movella DOT Complete Quaternion payload must be 32 to 40 bytes.")

    ts_us, qw, qx, qy, qz, ax, ay, az = struct.unpack_from("<Ifffffff", payload, 0)
    floats = (qw, qx, qy, qz, ax, ay, az)
    if not all(math.isfinite(val) for val in floats):
        raise ValueError("Movella DOT payload contains non-finite float values.")

    norm = math.sqrt(qw * qw + qx * qx + qy * qy + qz * qz)
    if not (0.85 <= norm <= 1.15):
        raise ValueError(
            "Movella DOT quaternion norm lies outside valid unit tolerance [0.85, 1.15]."
        )

    w = qw / norm
    x = qx / norm
    y = qy / norm
    z = qz / norm

    roll_deg = math.degrees(math.atan2(2.0 * (w * x + y * z), 1.0 - 2.0 * (x * x + y * y)))
    sinp = max(-1.0, min(1.0, 2.0 * (w * y - z * x)))
    pitch_deg = math.degrees(math.asin(sinp))
    yaw_deg = math.degrees(math.atan2(2.0 * (w * z + x * y), 1.0 - 2.0 * (y * y + z * z)))

    return MovellaDotSample(
        timestamp_us=int(ts_us),
        quat_w=w,
        quat_x=x,
        quat_y=y,
        quat_z=z,
        free_accel_m_s2=(float(ax), float(ay), float(az)),
        roll_deg=roll_deg,
        pitch_deg=pitch_deg,
        yaw_deg=yaw_deg,
    )
