# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bluetooth SIG Standard GATT Biosignal & Device-Information Codecs
"""Standard Bluetooth SIG GATT profile decoders with strict IEEE-11073 validation.

Implements primary-source binary decoders for four standard Bluetooth SIG GATT
services without vendor lock-in:

* Pulse Oximeter Service (``0x1822``, Bluetooth SIG Pulse Oximeter Service
  Specification v1.0.1): PLX Spot-Check Measurement (``0x2A5E``) and PLX
  Continuous Measurement (``0x2A5F``) using IEEE-11073 16-bit SFLOAT
  (``medfloat16``, Bluetooth SIG GATT Specification Supplement 2026-09-09,
  Table 2.1).
* Health Thermometer Service (``0x1809``, Bluetooth SIG GATT Specification
  Supplement 2026-09-09, §3.239 and §3.242): Temperature Measurement
  (``0x2A1C``) and Intermediate Temperature (``0x2A1E``) using IEEE-11073
  32-bit FLOAT (``medfloat32``, Table 2.1), converting Fahrenheit payloads via
  ``Cel = (F − 32) * 5 / 9`` and validating body-site codes ``1..9``.
* Battery Service (``0x180F``): Battery Level (``0x2A19``) percentage in
  ``0..100 %``.
* Device Information Service (``0x180A``): Manufacturer (``0x2A29``), Model
  (``0x2A24``), Firmware (``0x2A26``), Hardware (``0x2A27``), and Software
  (``0x2A28``) UTF-8 descriptors plus pseudonymous SHA-256 hashing of raw
  Serial Number (``0x2A25``) strings.

All IEEE-11073 reserved sentinels (``+INFINITY``, ``NaN``, ``NRes``, ``RFU``,
``−INFINITY``), truncated or trailing bytes, invalid flags, and out-of-range
physical readings fail closed with :class:`BleSigProfileError`.
"""

from __future__ import annotations

import hashlib
import math
import struct
from dataclasses import dataclass

#: Bluetooth SIG Pulse Oximeter Service UUID (16-bit ``0x1822``).
BLE_PLX_SERVICE_UUID = 0x1822

#: Bluetooth SIG PLX Spot-Check Measurement characteristic UUID (``0x2A5E``).
BLE_PLX_SPOT_CHECK_UUID = 0x2A5E

#: Bluetooth SIG PLX Continuous Measurement characteristic UUID (``0x2A5F``).
BLE_PLX_CONTINUOUS_UUID = 0x2A5F

#: Bluetooth SIG Health Thermometer Service UUID (``0x1809``).
BLE_HEALTH_THERMOMETER_SERVICE_UUID = 0x1809

#: Bluetooth SIG Temperature Measurement characteristic UUID (``0x2A1C``).
BLE_TEMPERATURE_MEASUREMENT_UUID = 0x2A1C

#: Bluetooth SIG Intermediate Temperature characteristic UUID (``0x2A1E``).
BLE_INTERMEDIATE_TEMPERATURE_UUID = 0x2A1E

#: Bluetooth SIG Battery Service UUID (``0x180F``).
BLE_BATTERY_SERVICE_UUID = 0x180F

#: Bluetooth SIG Battery Level characteristic UUID (``0x2A19``).
BLE_BATTERY_LEVEL_UUID = 0x2A19

#: Bluetooth SIG Device Information Service UUID (``0x180A``).
BLE_DEVICE_INFO_SERVICE_UUID = 0x180A

#: Bluetooth SIG DIS Model Number String characteristic UUID (``0x2A24``).
BLE_DIS_MODEL_NUMBER_UUID = 0x2A24

#: Bluetooth SIG DIS Serial Number String characteristic UUID (``0x2A25``).
BLE_DIS_SERIAL_NUMBER_UUID = 0x2A25

#: Bluetooth SIG DIS Firmware Revision String characteristic UUID (``0x2A26``).
BLE_DIS_FIRMWARE_REVISION_UUID = 0x2A26

#: Bluetooth SIG DIS Hardware Revision String characteristic UUID (``0x2A27``).
BLE_DIS_HARDWARE_REVISION_UUID = 0x2A27

#: Bluetooth SIG DIS Software Revision String characteristic UUID (``0x2A28``).
BLE_DIS_SOFTWARE_REVISION_UUID = 0x2A28

#: Bluetooth SIG DIS Manufacturer Name String characteristic UUID (``0x2A29``).
BLE_DIS_MANUFACTURER_NAME_UUID = 0x2A29

#: Bluetooth SIG Health Thermometer Temperature Type enumeration (1..9).
BLE_TEMPERATURE_TYPES: dict[int, str] = {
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

_SFLOAT_SENTINELS: dict[int, str] = {
    0x07FE: "+INFINITY",
    0x07FF: "NaN",
    0x0800: "NRes",
    0x0801: "RFU",
    0x0802: "-INFINITY",
}

_FLOAT_SENTINELS: dict[int, str] = {
    0x007FFFFE: "+INFINITY",
    0x007FFFFF: "NaN",
    0x00800000: "NRes",
    0x00800001: "RFU",
    0x00800002: "-INFINITY",
}

_MAX_DIS_TEXT_LEN = 256
_MAX_PULSE_RATE_BPM = 300.0
_MIN_SENSOR_TEMP_CEL = -50.0
_MAX_SENSOR_TEMP_CEL = 100.0


class BleSigProfileError(ValueError):
    """Raised when a Bluetooth SIG GATT characteristic payload fails validation."""


@dataclass(frozen=True)
class BleGattDateTime:
    """Decoded 7-byte Bluetooth SIG GATT ``Date Time`` structure.

    Attributes
    ----------
    year : int
        Year (``0`` for unknown or ``1582..9999``).
    month : int
        Month (``0`` for unknown or ``1..12``).
    day : int
        Day of month (``0`` for unknown or ``1..31``).
    hour : int
        Hour of day (``0..23``).
    minute : int
        Minute of hour (``0..59``).
    second : int
        Second of minute (``0..59``).
    """

    year: int
    month: int
    day: int
    hour: int
    minute: int
    second: int


@dataclass(frozen=True)
class BlePlxMeasurement:
    """Decoded Bluetooth SIG PLX Continuous (``0x2A5F``) or Spot-Check (``0x2A5E``) sample.

    Attributes
    ----------
    kind : str
        Either ``"continuous"`` or ``"spot_check"``.
    spo2_pct : float
        Normal-response peripheral oxygen saturation percentage in ``(0, 100] %``.
    pulse_rate_bpm : float
        Normal-response pulse rate in beats per minute ``(0, 300]``.
    spo2_fast_pct : float | None
        Optional fast-response SpO2 percentage (``0x2A5F`` bit 0).
    pulse_rate_fast_bpm : float | None
        Optional fast-response pulse rate in BPM (``0x2A5F`` bit 0).
    spo2_slow_pct : float | None
        Optional slow-response SpO2 percentage (``0x2A5F`` bit 1).
    pulse_rate_slow_bpm : float | None
        Optional slow-response pulse rate in BPM (``0x2A5F`` bit 1).
    timestamp : BleGattDateTime | None
        Optional 7-byte GATT timestamp (``0x2A5E`` bit 0).
    measurement_status : int | None
        Optional 16-bit measurement status bitfield.
    device_and_sensor_status : int | None
        Optional 24-bit device and sensor status bitfield.
    pulse_amplitude_index_pct : float | None
        Optional pulse amplitude index (PAI) percentage in ``[0, 100] %``.
    device_clock_not_set : bool
        ``True`` when ``0x2A5E`` bit 4 marks the sensor clock unset.
    """

    kind: str
    spo2_pct: float
    pulse_rate_bpm: float
    spo2_fast_pct: float | None = None
    pulse_rate_fast_bpm: float | None = None
    spo2_slow_pct: float | None = None
    pulse_rate_slow_bpm: float | None = None
    timestamp: BleGattDateTime | None = None
    measurement_status: int | None = None
    device_and_sensor_status: int | None = None
    pulse_amplitude_index_pct: float | None = None
    device_clock_not_set: bool = False


@dataclass(frozen=True)
class BleTemperatureMeasurement:
    """Decoded Bluetooth SIG Health Thermometer (``0x2A1C`` / ``0x2A1E``) reading.

    Attributes
    ----------
    celsius : float
        Temperature normalised into degrees Celsius (``Cel``).
    source_unit : str
        Original wire unit, ``"Cel"`` or ``"[degF]"``.
    source_value : float
        Original decoded IEEE-11073 FLOAT value before Fahrenheit conversion.
    timestamp : BleGattDateTime | None
        Optional 7-byte GATT timestamp (bit 1).
    temperature_type : str | None
        Optional body measurement site name from ``BLE_TEMPERATURE_TYPES`` (bit 2).
    """

    celsius: float
    source_unit: str
    source_value: float
    timestamp: BleGattDateTime | None = None
    temperature_type: str | None = None


@dataclass(frozen=True)
class BleDeviceInformation:
    """Sanitised Bluetooth SIG Device Information Service (``0x180A``) metadata.

    Raw serial numbers are never stored; :attr:`hardware_id_hash` carries a
    pseudonymous ``sha256:<hex>`` digest when a serial string is provided.
    """

    manufacturer: str | None = None
    model: str | None = None
    firmware: str | None = None
    hardware_revision: str | None = None
    software_revision: str | None = None
    hardware_id_hash: str | None = None


def decode_ieee11073_sfloat(raw_u16: int) -> float:
    """Decode an unsigned 16-bit IEEE-11073-20601 SFLOAT value fail closed.

    Rejects booleans, out-of-range integers, and all five IEEE-11073 special
    sentinels (``+INFINITY``, ``NaN``, ``NRes``, ``RFU``, ``−INFINITY``).
    """
    if isinstance(raw_u16, bool) or not (0 <= raw_u16 <= 0xFFFF):
        raise BleSigProfileError("IEEE-11073 SFLOAT requires a uint16 in 0..65535")
    sentinel = _SFLOAT_SENTINELS.get(raw_u16)
    if sentinel is not None:
        raise BleSigProfileError(f"IEEE-11073 SFLOAT carries reserved sentinel {sentinel}")
    mantissa = raw_u16 & 0x0FFF
    if mantissa >= 0x0800:
        mantissa -= 0x1000
    exponent = (raw_u16 >> 12) & 0x0F
    if exponent >= 0x08:
        exponent -= 0x10
    return float(mantissa) * (10.0**exponent)


def decode_ieee11073_float(raw_u32: int) -> float:
    """Decode an unsigned 32-bit IEEE-11073-20601 FLOAT value fail closed.

    Rejects booleans, out-of-range integers, all five IEEE-11073 special
    sentinels when exponent is zero, and exponents overflowing IEEE-754 float64.
    """
    if isinstance(raw_u32, bool) or not (0 <= raw_u32 <= 0xFFFFFFFF):
        raise BleSigProfileError("IEEE-11073 FLOAT requires a uint32 in 0..4294967295")
    raw_mantissa = raw_u32 & 0x00FFFFFF
    raw_exp = (raw_u32 >> 24) & 0xFF
    if raw_exp == 0:
        sentinel = _FLOAT_SENTINELS.get(raw_mantissa)
        if sentinel is not None:
            raise BleSigProfileError(f"IEEE-11073 FLOAT carries reserved sentinel {sentinel}")
    mantissa = raw_mantissa - 0x01000000 if raw_mantissa >= 0x00800000 else raw_mantissa
    exponent = raw_exp - 0x100 if raw_exp >= 0x80 else raw_exp
    try:
        value = float(mantissa) * (10.0**exponent)
    except OverflowError as exc:
        raise BleSigProfileError("IEEE-11073 FLOAT overflows finite float64") from exc
    if not math.isfinite(value):
        raise BleSigProfileError("IEEE-11073 FLOAT resolved to non-finite value")
    return value


def _parse_gatt_date_time(raw: bytes, offset: int) -> tuple[BleGattDateTime, int]:
    """Decode a 7-byte Bluetooth SIG GATT Date Time starting at ``offset``."""
    if offset + 7 > len(raw):
        raise BleSigProfileError("truncated GATT Date Time field (requires 7 bytes)")
    year, month, day, hour, minute, second = struct.unpack_from("<HBBBBB", raw, offset)
    if year != 0 and not (1582 <= year <= 9999):
        raise BleSigProfileError(f"GATT Date Time year out of range: {year}")
    if not (0 <= month <= 12) or not (0 <= day <= 31):
        raise BleSigProfileError(f"GATT Date Time month/day out of range: {month}/{day}")
    if hour > 23 or minute > 59 or second > 59:
        raise BleSigProfileError(
            f"GATT Date Time time-of-day out of range: {hour}:{minute}:{second}"
        )
    return BleGattDateTime(year, month, day, hour, minute, second), offset + 7


def _validate_spo2_and_pr(spo2: float, pr: float, label: str) -> None:
    """Validate SpO2 percentage ``(0, 100]`` and pulse rate ``(0, 300]`` BPM."""
    if not (0.0 < spo2 <= 100.0):
        raise BleSigProfileError(f"PLX {label} SpO2 out of range (0, 100] %: {spo2}")
    if not (0.0 < pr <= _MAX_PULSE_RATE_BPM):
        raise BleSigProfileError(
            f"PLX {label} pulse rate out of range (0, {_MAX_PULSE_RATE_BPM}] BPM: {pr}"
        )


def _read_u16_sfloat(raw: bytes, offset: int, label: str) -> tuple[float, int]:
    """Read one 2-byte little-endian IEEE-11073 SFLOAT at ``offset``."""
    if offset + 2 > len(raw):
        raise BleSigProfileError(f"truncated {label} SFLOAT field")
    (word,) = struct.unpack_from("<H", raw, offset)
    return decode_ieee11073_sfloat(word), offset + 2


def parse_ble_plx_continuous(payload: bytes | bytearray | memoryview) -> BlePlxMeasurement:
    """Parse a Bluetooth SIG PLX Continuous Measurement (``0x2A5F``) notification."""
    raw = bytes(payload)
    if len(raw) < 5:
        raise BleSigProfileError("PLX Continuous (0x2A5F) requires at least 5 bytes")
    flags = raw[0]
    offset = 1
    spo2, offset = _read_u16_sfloat(raw, offset, "SpO2 normal")
    pr, offset = _read_u16_sfloat(raw, offset, "PR normal")
    _validate_spo2_and_pr(spo2, pr, "normal")

    spo2_fast: float | None = None
    pr_fast: float | None = None
    if flags & 0x01:
        spo2_fast, offset = _read_u16_sfloat(raw, offset, "SpO2 fast")
        pr_fast, offset = _read_u16_sfloat(raw, offset, "PR fast")
        _validate_spo2_and_pr(spo2_fast, pr_fast, "fast")

    spo2_slow: float | None = None
    pr_slow: float | None = None
    if flags & 0x02:
        spo2_slow, offset = _read_u16_sfloat(raw, offset, "SpO2 slow")
        pr_slow, offset = _read_u16_sfloat(raw, offset, "PR slow")
        _validate_spo2_and_pr(spo2_slow, pr_slow, "slow")

    meas_status: int | None = None
    if flags & 0x04:
        if offset + 2 > len(raw):
            raise BleSigProfileError("truncated PLX measurement status field")
        (meas_status,) = struct.unpack_from("<H", raw, offset)
        offset += 2

    sensor_status: int | None = None
    if flags & 0x08:
        if offset + 3 > len(raw):
            raise BleSigProfileError("truncated PLX device and sensor status field")
        sensor_status = raw[offset] | (raw[offset + 1] << 8) | (raw[offset + 2] << 16)
        offset += 3

    pai: float | None = None
    if flags & 0x10:
        pai, offset = _read_u16_sfloat(raw, offset, "pulse amplitude index")
        if not (0.0 <= pai <= 100.0):
            raise BleSigProfileError(f"PLX pulse amplitude index out of [0, 100] %: {pai}")

    if offset != len(raw):
        raise BleSigProfileError(
            f"PLX Continuous (0x2A5F) contains {len(raw) - offset} unexpected trailing bytes"
        )
    return BlePlxMeasurement(
        kind="continuous",
        spo2_pct=spo2,
        pulse_rate_bpm=pr,
        spo2_fast_pct=spo2_fast,
        pulse_rate_fast_bpm=pr_fast,
        spo2_slow_pct=spo2_slow,
        pulse_rate_slow_bpm=pr_slow,
        measurement_status=meas_status,
        device_and_sensor_status=sensor_status,
        pulse_amplitude_index_pct=pai,
    )


def parse_ble_plx_spot_check(payload: bytes | bytearray | memoryview) -> BlePlxMeasurement:
    """Parse a Bluetooth SIG PLX Spot-Check Measurement (``0x2A5E``) indication."""
    raw = bytes(payload)
    if len(raw) < 5:
        raise BleSigProfileError("PLX Spot-Check (0x2A5E) requires at least 5 bytes")
    flags = raw[0]
    offset = 1
    spo2, offset = _read_u16_sfloat(raw, offset, "SpO2 spot-check")
    pr, offset = _read_u16_sfloat(raw, offset, "PR spot-check")
    _validate_spo2_and_pr(spo2, pr, "spot-check")

    timestamp: BleGattDateTime | None = None
    if flags & 0x01:
        timestamp, offset = _parse_gatt_date_time(raw, offset)

    meas_status: int | None = None
    if flags & 0x02:
        if offset + 2 > len(raw):
            raise BleSigProfileError("truncated PLX spot-check measurement status field")
        (meas_status,) = struct.unpack_from("<H", raw, offset)
        offset += 2

    sensor_status: int | None = None
    if flags & 0x04:
        if offset + 3 > len(raw):
            raise BleSigProfileError("truncated PLX spot-check device and sensor status field")
        sensor_status = raw[offset] | (raw[offset + 1] << 8) | (raw[offset + 2] << 16)
        offset += 3

    pai: float | None = None
    if flags & 0x08:
        pai, offset = _read_u16_sfloat(raw, offset, "spot-check pulse amplitude index")
        if not (0.0 <= pai <= 100.0):
            raise BleSigProfileError(f"PLX pulse amplitude index out of [0, 100] %: {pai}")

    if offset != len(raw):
        raise BleSigProfileError(
            f"PLX Spot-Check (0x2A5E) contains {len(raw) - offset} unexpected trailing bytes"
        )
    return BlePlxMeasurement(
        kind="spot_check",
        spo2_pct=spo2,
        pulse_rate_bpm=pr,
        timestamp=timestamp,
        measurement_status=meas_status,
        device_and_sensor_status=sensor_status,
        pulse_amplitude_index_pct=pai,
        device_clock_not_set=bool(flags & 0x10),
    )


def parse_ble_temperature_measurement(
    payload: bytes | bytearray | memoryview,
) -> BleTemperatureMeasurement:
    """Parse a Bluetooth SIG Health Thermometer (``0x2A1C`` / ``0x2A1E``) payload."""
    raw = bytes(payload)
    if len(raw) < 5:
        raise BleSigProfileError("Health Thermometer (0x2A1C) requires at least 5 bytes")
    flags = raw[0]
    (raw_float,) = struct.unpack_from("<I", raw, 1)
    source_value = decode_ieee11073_float(raw_float)
    is_fahrenheit = bool(flags & 0x01)
    celsius = (source_value - 32.0) * (5.0 / 9.0) if is_fahrenheit else source_value
    if not (_MIN_SENSOR_TEMP_CEL <= celsius <= _MAX_SENSOR_TEMP_CEL):
        raise BleSigProfileError(
            f"Health Thermometer reading out of physical range [-50, 100] Cel: {celsius}"
        )
    offset = 5
    timestamp: BleGattDateTime | None = None
    if flags & 0x02:
        timestamp, offset = _parse_gatt_date_time(raw, offset)

    temp_type: str | None = None
    if flags & 0x04:
        if offset + 1 > len(raw):
            raise BleSigProfileError("truncated Health Thermometer temperature type byte")
        type_code = raw[offset]
        offset += 1
        temp_type = BLE_TEMPERATURE_TYPES.get(type_code)
        if temp_type is None:
            raise BleSigProfileError(f"unknown Health Thermometer type code {type_code}")

    if offset != len(raw):
        raise BleSigProfileError(
            f"Health Thermometer payload contains {len(raw) - offset} unexpected trailing bytes"
        )
    return BleTemperatureMeasurement(
        celsius=celsius,
        source_unit="[degF]" if is_fahrenheit else "Cel",
        source_value=source_value,
        timestamp=timestamp,
        temperature_type=temp_type,
    )


def parse_ble_battery_level(payload: bytes | bytearray | memoryview) -> int:
    """Parse a Bluetooth SIG Battery Level (``0x2A19``) percentage in ``0..100``."""
    raw = bytes(payload)
    if len(raw) != 1:
        raise BleSigProfileError("Battery Level (0x2A19) requires exactly 1 byte")
    level = raw[0]
    if level > 100:
        raise BleSigProfileError(f"Battery Level out of range 0..100 %: {level}")
    return level


def parse_ble_dis_text(payload: bytes | bytearray | memoryview) -> str:
    """Decode and sanitise a Bluetooth SIG Device Information (``0x180A``) UTF-8 string."""
    raw = bytes(payload).rstrip(b"\x00")
    try:
        text = raw.decode("utf-8").strip()
    except UnicodeDecodeError as exc:
        raise BleSigProfileError("Device Information string is not valid UTF-8") from exc
    if not text or len(text) > _MAX_DIS_TEXT_LEN:
        raise BleSigProfileError(
            f"Device Information string must contain 1..{_MAX_DIS_TEXT_LEN} characters"
        )
    if any(ord(ch) < 0x20 or 0x7F <= ord(ch) <= 0x9F for ch in text):
        raise BleSigProfileError("Device Information string contains disallowed control characters")
    return text


def hash_ble_serial_number(payload: bytes | bytearray | memoryview) -> str:
    """Hash a raw DIS Serial Number (``0x2A25``) into a pseudonymous ``sha256:<hex>`` token."""
    text = parse_ble_dis_text(payload)
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def parse_ble_device_information(
    *,
    manufacturer: bytes | bytearray | memoryview | None = None,
    model: bytes | bytearray | memoryview | None = None,
    firmware: bytes | bytearray | memoryview | None = None,
    hardware_revision: bytes | bytearray | memoryview | None = None,
    software_revision: bytes | bytearray | memoryview | None = None,
    serial_number: bytes | bytearray | memoryview | None = None,
) -> BleDeviceInformation:
    """Decode optional raw ``0x180A`` DIS characteristic buffers into sanitised metadata."""
    return BleDeviceInformation(
        manufacturer=parse_ble_dis_text(manufacturer) if manufacturer is not None else None,
        model=parse_ble_dis_text(model) if model is not None else None,
        firmware=parse_ble_dis_text(firmware) if firmware is not None else None,
        hardware_revision=(
            parse_ble_dis_text(hardware_revision) if hardware_revision is not None else None
        ),
        software_revision=(
            parse_ble_dis_text(software_revision) if software_revision is not None else None
        ),
        hardware_id_hash=(
            hash_ble_serial_number(serial_number) if serial_number is not None else None
        ),
    )


__all__ = [
    "BLE_BATTERY_LEVEL_UUID",
    "BLE_BATTERY_SERVICE_UUID",
    "BLE_DEVICE_INFO_SERVICE_UUID",
    "BLE_DIS_FIRMWARE_REVISION_UUID",
    "BLE_DIS_HARDWARE_REVISION_UUID",
    "BLE_DIS_MANUFACTURER_NAME_UUID",
    "BLE_DIS_MODEL_NUMBER_UUID",
    "BLE_DIS_SERIAL_NUMBER_UUID",
    "BLE_DIS_SOFTWARE_REVISION_UUID",
    "BLE_HEALTH_THERMOMETER_SERVICE_UUID",
    "BLE_INTERMEDIATE_TEMPERATURE_UUID",
    "BLE_PLX_CONTINUOUS_UUID",
    "BLE_PLX_SERVICE_UUID",
    "BLE_PLX_SPOT_CHECK_UUID",
    "BLE_TEMPERATURE_MEASUREMENT_UUID",
    "BLE_TEMPERATURE_TYPES",
    "BleDeviceInformation",
    "BleGattDateTime",
    "BlePlxMeasurement",
    "BleSigProfileError",
    "BleTemperatureMeasurement",
    "decode_ieee11073_float",
    "decode_ieee11073_sfloat",
    "hash_ble_serial_number",
    "parse_ble_battery_level",
    "parse_ble_device_information",
    "parse_ble_dis_text",
    "parse_ble_plx_continuous",
    "parse_ble_plx_spot_check",
    "parse_ble_temperature_measurement",
]
