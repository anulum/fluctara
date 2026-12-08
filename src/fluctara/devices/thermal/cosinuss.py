# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cosinuss In-Ear Standard BLE SIG GATT Decoders
"""Standard Bluetooth SIG GATT characteristic parsers for Cosinuss in-ear sensors.

Implements decoding for the documented standard services exposed by Cosinuss
in-ear devices:

- Health Thermometer Service (``0x1809``) / Temperature Measurement (``0x2A1C``),
  IEEE-11073-20601 32-bit ``FLOAT`` in degrees Celsius or Fahrenheit.
- Heart Rate Service (``0x180D``) / Heart Rate Measurement (``0x2A37``), 8-bit or
  16-bit heart rate with optional sensor contact, energy expended, and RR intervals.
- IEEE-11073-20601 16-bit ``SFLOAT`` SpO2 and optical perfusion values.

References
----------
- Cosinuss BLE Developer Wiki (``https://wiki.cosinuss.com/_export/xhtml/public/ble``,
  retrieved 2026-12-06, SHA-256 ``a335d467974419ad``): services ``0x1809`` / ``0x2A1C``,
  ``0x180D`` / ``0x2A37``, and IEEE-11073-20601 16-bit ``SFLOAT`` SpO2 & perfusion.
- Bluetooth SIG GATT Specification Supplement (``medfloat16``, ``medfloat32``,
  Temperature Measurement ``0x2A1C``, Heart Rate Measurement ``0x2A37``).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Literal

from fluctara.devices.thermal.core_temp import (
    HYPERTHERMIA_ALERT_C,
    HYPOTHERMIA_ALERT_C,
    MAX_CORE_TEMP_C,
    MIN_CORE_TEMP_C,
    THERMAL_DEVICE_PROFILES,
)

COSINUSS_DEVICE_PROFILE = THERMAL_DEVICE_PROFILES[1]
"""Hardware reference descriptor for Cosinuss c-med alpha in-ear thermal/optical sensor."""

COSINUSS_HTS_SERVICE_UUID = 0x1809
"""Bluetooth SIG Health Thermometer Service UUID."""

COSINUSS_TEMPERATURE_CHAR_UUID = 0x2A1C
"""Bluetooth SIG Temperature Measurement characteristic UUID."""

COSINUSS_HRS_SERVICE_UUID = 0x180D
"""Bluetooth SIG Heart Rate Service UUID."""

COSINUSS_HEART_RATE_CHAR_UUID = 0x2A37
"""Bluetooth SIG Heart Rate Measurement characteristic UUID."""

_FLOAT32_RESERVED_MANTISSAS = frozenset(
    {0x007FFFFE, 0x007FFFFF, 0x00800000, 0x00800001, 0x00800002}
)
_SFLOAT16_RESERVED_VALUES = frozenset({0x07FE, 0x07FF, 0x0800, 0x0801, 0x0802})
_HTS_TEMPERATURE_TYPES: dict[int, str] = {
    1: "armpit",
    2: "body",
    3: "ear",
    4: "finger",
    5: "gastro_intestinal_tract",
    6: "mouth",
    7: "rectum",
    8: "toe",
    9: "tympanum",
}


@dataclass(frozen=True)
class CosinussTemperatureReading:
    """Decoded Bluetooth SIG ``0x2A1C`` in-ear temperature measurement.

    Attributes
    ----------
    temperature_c : float
        Temperature normalised to degrees Celsius within ``[30.0, 44.0]``.
    source_unit : Literal["Cel", "[degF]"]
        Original wire temperature unit from flags bit 0.
    temperature_type : str | None
        Optional body site name (codes ``1..9``) when flags bit 2 is set.
    has_timestamp : bool
        Whether the 7-byte GATT Date Time field was present (flags bit 1).
    hyperthermia_alert : bool
        ``True`` when ``temperature_c >= 38.5 °C``.
    hypothermia_alert : bool
        ``True`` when ``temperature_c <= 35.0 °C``.
    """

    temperature_c: float
    source_unit: Literal["Cel", "[degF]"]
    temperature_type: str | None
    has_timestamp: bool
    hyperthermia_alert: bool
    hypothermia_alert: bool


@dataclass(frozen=True)
class CosinussHeartRateReading:
    """Decoded Bluetooth SIG ``0x2A37`` optical in-ear heart rate measurement.

    Attributes
    ----------
    heart_rate_bpm : int
        Heart rate in beats per minute within ``[25, 250]``.
    sensor_contact_detected : bool | None
        ``True`` / ``False`` when sensor contact reporting is supported, else ``None``.
    energy_expended_kj : int | None
        Optional cumulative energy expended in kilojoules.
    rr_intervals_ms : tuple[float, ...]
        Zero or more RR intervals converted from ``1/1024 s`` ticks to milliseconds.
    """

    heart_rate_bpm: int
    sensor_contact_detected: bool | None
    energy_expended_kj: int | None
    rr_intervals_ms: tuple[float, ...]


def decode_ieee11073_float32(raw_u32: int) -> float:
    """Decode one IEEE-11073-20601 32-bit ``FLOAT`` failing closed on reserved sentinels.

    Parameters
    ----------
    raw_u32 : int
        Unsigned 32-bit wire integer (low 24 bits signed mantissa, top 8 bits signed exponent).

    Returns
    -------
    float
        Finite decimal floating-point value ``mantissa * 10 ** exponent``.

    Raises
    ------
    ValueError
        When ``raw_u32`` is outside ``[0, 0xFFFFFFFF]`` or encodes a reserved sentinel
        (``NaN``, ``NRes``, ``±INFINITY``, ``RFU``).
    """
    if not (0 <= raw_u32 <= 0xFFFFFFFF):
        raise ValueError("IEEE-11073 FLOAT requires an unsigned 32-bit integer.")
    raw_mantissa = raw_u32 & 0x00FFFFFF
    raw_exponent = (raw_u32 >> 24) & 0xFF
    if raw_exponent == 0 and raw_mantissa in _FLOAT32_RESERVED_MANTISSAS:
        raise ValueError(f"IEEE-11073 FLOAT reserved sentinel 0x{raw_u32:08x}.")
    mantissa = raw_mantissa - 0x01000000 if raw_mantissa >= 0x00800000 else raw_mantissa
    exponent = raw_exponent - 0x100 if raw_exponent >= 0x80 else raw_exponent
    return float(mantissa) * (10.0**exponent)


def decode_ieee11073_sfloat16(raw_u16: int) -> float:
    """Decode one IEEE-11073-20601 16-bit ``SFLOAT`` failing closed on reserved sentinels.

    Parameters
    ----------
    raw_u16 : int
        Unsigned 16-bit wire integer (low 12 bits signed mantissa, top 4 bits signed exponent).

    Returns
    -------
    float
        Finite decimal floating-point value ``mantissa * 10 ** exponent``.

    Raises
    ------
    ValueError
        When ``raw_u16`` is outside ``[0, 0xFFFF]`` or encodes a reserved sentinel.
    """
    if not (0 <= raw_u16 <= 0xFFFF):
        raise ValueError("IEEE-11073 SFLOAT requires an unsigned 16-bit integer.")
    if raw_u16 in _SFLOAT16_RESERVED_VALUES:
        raise ValueError(f"IEEE-11073 SFLOAT reserved sentinel 0x{raw_u16:04x}.")
    raw_mantissa = raw_u16 & 0x0FFF
    raw_exponent = (raw_u16 >> 12) & 0x0F
    mantissa = raw_mantissa - 0x1000 if raw_mantissa >= 0x0800 else raw_mantissa
    exponent = raw_exponent - 0x10 if raw_exponent >= 0x08 else raw_exponent
    return float(mantissa) * (10.0**exponent)


def parse_cosinuss_temperature_2a1c(payload: bytes | bytearray) -> CosinussTemperatureReading:
    """Decode a standard Bluetooth SIG ``0x2A1C`` Temperature Measurement payload.

    Parameters
    ----------
    payload : bytes | bytearray
        Raw BLE GATT indication bytes (5 bytes base + optional 7-byte Date Time +
        optional 1-byte Temperature Type).

    Returns
    -------
    CosinussTemperatureReading
        Validated Celsius temperature, unit provenance, optional site type, and alerts.

    Raises
    ------
    ValueError
        When ``payload`` length disagrees with flags, uses an unknown temperature type
        code, contains a reserved IEEE-11073 sentinel, or lies outside ``[30.0, 44.0] °C``.
    """
    if len(payload) < 5:
        raise ValueError("Bluetooth SIG 0x2A1C Temperature Measurement requires >= 5 bytes.")
    flags = payload[0]
    is_fahrenheit = bool(flags & 0x01)
    has_timestamp = bool(flags & 0x02)
    has_type = bool(flags & 0x04)
    expected_len = 5 + (7 if has_timestamp else 0) + (1 if has_type else 0)
    if len(payload) != expected_len:
        raise ValueError(
            f"Bluetooth SIG 0x2A1C payload length {len(payload)} does not match "
            f"expected {expected_len} bytes for flags 0x{flags:02x}."
        )
    (raw_u32,) = struct.unpack_from("<I", payload, 1)
    raw_temp = decode_ieee11073_float32(raw_u32)
    temp_c = (raw_temp - 32.0) * 5.0 / 9.0 if is_fahrenheit else raw_temp
    if not (MIN_CORE_TEMP_C <= temp_c <= MAX_CORE_TEMP_C):
        raise ValueError("Cosinuss temperature lies outside [30.0, 44.0] °C.")

    offset = 5 + (7 if has_timestamp else 0)
    temp_type: str | None = None
    if has_type:
        type_code = int(payload[offset])
        if type_code not in _HTS_TEMPERATURE_TYPES:
            raise ValueError(f"Unknown Bluetooth SIG Temperature Type code {type_code}.")
        temp_type = _HTS_TEMPERATURE_TYPES[type_code]

    return CosinussTemperatureReading(
        temperature_c=temp_c,
        source_unit="[degF]" if is_fahrenheit else "Cel",
        temperature_type=temp_type,
        has_timestamp=has_timestamp,
        hyperthermia_alert=temp_c >= HYPERTHERMIA_ALERT_C,
        hypothermia_alert=temp_c <= HYPOTHERMIA_ALERT_C,
    )


def parse_cosinuss_heart_rate_2a37(payload: bytes | bytearray) -> CosinussHeartRateReading:
    """Decode a standard Bluetooth SIG ``0x2A37`` Heart Rate Measurement payload.

    Parameters
    ----------
    payload : bytes | bytearray
        Raw BLE GATT notification bytes from characteristic ``0x2A37``.

    Returns
    -------
    CosinussHeartRateReading
        Validated heart rate (BPM), sensor contact status, energy expended, and RR list.

    Raises
    ------
    ValueError
        When ``payload`` is truncated, has odd trailing RR bytes, or heart rate lies
        outside ``[25, 250]`` BPM.
    """
    if len(payload) < 2:
        raise ValueError("Bluetooth SIG 0x2A37 Heart Rate Measurement requires >= 2 bytes.")
    flags = payload[0]
    is_u16 = bool(flags & 0x01)
    contact_supported = bool(flags & 0x04)
    contact_detected: bool | None = bool(flags & 0x02) if contact_supported else None
    has_energy = bool(flags & 0x08)
    has_rr = bool(flags & 0x10)

    offset = 1
    hr_size = 2 if is_u16 else 1
    if len(payload) < offset + hr_size:
        raise ValueError("Bluetooth SIG 0x2A37 payload truncated in heart rate field.")
    if is_u16:
        (hr_bpm,) = struct.unpack_from("<H", payload, offset)
    else:
        hr_bpm = int(payload[offset])
    offset += hr_size
    if not (25 <= hr_bpm <= 250):
        raise ValueError("Cosinuss heart_rate_bpm lies outside [25, 250] bpm.")

    energy_kj: int | None = None
    if has_energy:
        if len(payload) < offset + 2:
            raise ValueError("Bluetooth SIG 0x2A37 payload truncated in energy expended field.")
        (energy_kj,) = struct.unpack_from("<H", payload, offset)
        offset += 2

    rr_list: list[float] = []
    if has_rr:
        rem = len(payload) - offset
        if rem < 2 or rem % 2 != 0:
            raise ValueError("Bluetooth SIG 0x2A37 RR-interval payload must be >= 2 even bytes.")
        for pos in range(offset, len(payload), 2):
            (ticks,) = struct.unpack_from("<H", payload, pos)
            rr_list.append(ticks * 1000.0 / 1024.0)
    elif offset != len(payload):
        raise ValueError("Bluetooth SIG 0x2A37 payload contains unexpected trailing bytes.")

    return CosinussHeartRateReading(
        heart_rate_bpm=hr_bpm,
        sensor_contact_detected=contact_detected,
        energy_expended_kj=energy_kj,
        rr_intervals_ms=tuple(rr_list),
    )


def parse_cosinuss_spo2_sfloat(payload: bytes | bytearray) -> float:
    """Decode one 2-byte IEEE-11073 ``SFLOAT`` SpO2 percentage reading in ``[50.0, 100.0]``.

    Parameters
    ----------
    payload : bytes | bytearray
        Exact 2-byte little-endian IEEE-11073 16-bit ``SFLOAT``.

    Returns
    -------
    float
        Validated SpO2 percentage within ``[50.0, 100.0]``.

    Raises
    ------
    ValueError
        When ``payload`` is not 2 bytes, encodes a sentinel, or lies outside ``[50.0, 100.0]``.
    """
    if len(payload) != 2:
        raise ValueError("Cosinuss SFLOAT SpO2 payload must be exactly 2 bytes.")
    (raw_u16,) = struct.unpack_from("<H", payload, 0)
    spo2 = decode_ieee11073_sfloat16(raw_u16)
    if not (50.0 <= spo2 <= 100.0):
        raise ValueError("Cosinuss spo2_pct lies outside [50.0, 100.0] %.")
    return spo2


def parse_cosinuss_perfusion_sfloat(payload: bytes | bytearray) -> float:
    """Decode one 2-byte IEEE-11073 ``SFLOAT`` optical perfusion index in ``[0.0, 100.0]``.

    Parameters
    ----------
    payload : bytes | bytearray
        Exact 2-byte little-endian IEEE-11073 16-bit ``SFLOAT``.

    Returns
    -------
    float
        Validated non-negative optical perfusion percentage within ``[0.0, 100.0]``.

    Raises
    ------
    ValueError
        When ``payload`` is not 2 bytes, encodes a sentinel, or lies outside ``[0.0, 100.0]``.
    """
    if len(payload) != 2:
        raise ValueError("Cosinuss SFLOAT perfusion payload must be exactly 2 bytes.")
    (raw_u16,) = struct.unpack_from("<H", payload, 0)
    perfusion = decode_ieee11073_sfloat16(raw_u16)
    if not (0.0 <= perfusion <= 100.0):
        raise ValueError("Cosinuss perfusion index lies outside [0.0, 100.0].")
    return perfusion
