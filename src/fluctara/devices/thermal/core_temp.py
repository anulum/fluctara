# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Heat-Flux Core Body Temperature BLE GATT Parser
"""Open BLE GATT parser for greenTEG CORE heat-flux core body temperature sensors.

Implements the exact wire layout of the CoreTemp BLE Service Specification V2.2
(Tables 2, 3, and 4) and the worked example in the CORE Connectivity
Implementation Notes (Table 5).

References
----------
- greenTEG AG, *CoreTemp BLE Service Specification* V2.2 (2024-07-04),
  ``CoreBodyTemp/CoreBodyTemp`` commit ``6e058de6205ce2fcd8f7a42274ceeb945ab744fa``,
  Tables 2–4 and *CORE Connectivity Implementation Notes* Table 5.
- ISO 9886:2004, *Ergonomics — Evaluation of thermal strain by physiological
  measurements* (38.5 °C upper core body temperature physiological strain limit).
- D. J. A. Brown et al., *Accidental Hypothermia*, New England Journal of Medicine
  367:1930–1938 (2012), doi:10.1056/NEJMra1114208 (<= 35.0 °C hypothermia threshold).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Literal

GREENTEG_CORE_SERVICE_UUID = "00002100-5b1e-4347-b07c-97b514dae121"
"""greenTEG CORE BLE GATT Core Body Temperature service UUID."""

GREENTEG_CORE_CHAR_UUID = "00002101-5b1e-4347-b07c-97b514dae121"
"""greenTEG CORE BLE GATT Core Body Temperature measurement characteristic UUID."""

CORE_DATA_NOT_AVAILABLE = 0x7FFF
"""Signed 16-bit sentinel (``32767``) indicating 'Data not available' per §3.1.1.2."""

MIN_CORE_TEMP_C = 30.0
"""Lower physiological core body temperature bound in degrees Celsius."""

MAX_CORE_TEMP_C = 44.0
"""Upper physiological core body temperature bound in degrees Celsius."""

MIN_SKIN_TEMP_C = 15.0
"""Lower physiological skin temperature bound in degrees Celsius."""

MAX_SKIN_TEMP_C = 45.0
"""Upper physiological skin temperature bound in degrees Celsius."""

HYPERTHERMIA_ALERT_C = 38.5
"""Core body temperature alert limit (°C) per ISO 9886:2004 physiological strain guidance."""

HYPOTHERMIA_ALERT_C = 35.0
"""Core body temperature hypothermia limit (°C; Brown et al., NEJM 2012)."""

_CORE_QUALITY_LABELS: dict[int, str] = {
    0: "invalid",
    1: "poor",
    2: "fair",
    3: "good",
    4: "excellent",
    7: "not_available",
}

_FLAG_SKIN_TEMP = 0x01
_FLAG_CORE_RESERVED = 0x02
_FLAG_QUALITY_AND_STATE = 0x04
_FLAG_UNIT_FAHRENHEIT = 0x08
_FLAG_HEART_RATE = 0x10
_FLAG_HEAT_STRAIN_INDEX = 0x20
_FLAG_RESERVED_MASK = 0xC0

_QS_QUALITY_MASK = 0x07
_QS_RESERVED_BIT3 = 0x08
_QS_STATE_SHIFT = 4
_QS_STATE_MASK = 0x03
_QS_RESERVED_HIGH_MASK = 0xC0


@dataclass(frozen=True)
class ThermalDeviceProfile:
    """Reference descriptor for one open local thermal sensor family.

    Attributes
    ----------
    profile_id : str
        Stable lowercase identifier.
    display_name : str
        Human-readable thermal sensor name.
    nominal_rate_hz : float
        Nominal measurement rate in hertz.
    transport : str
        Required local acquisition transport.
    qualification_status : str
        Honest bench qualification status (``"ADAPTER_IMPLEMENTED_UNQUALIFIED"``).
    """

    profile_id: str
    display_name: str
    nominal_rate_hz: float
    transport: str
    qualification_status: str = "ADAPTER_IMPLEMENTED_UNQUALIFIED"


THERMAL_DEVICE_PROFILES: tuple[ThermalDeviceProfile, ...] = (
    ThermalDeviceProfile(
        profile_id="greenteg_core",
        display_name="greenTEG CORE Heat-Flux Core Body Temperature Sensor",
        nominal_rate_hz=1.0,
        transport="ble_gatt_local",
    ),
    ThermalDeviceProfile(
        profile_id="cosinuss_cmed_alpha",
        display_name="Cosinuss c-med alpha In-Ear Core Temp + HR + SpO2 (BLE SIG)",
        nominal_rate_hz=1.0,
        transport="ble_gatt_local",
    ),
)
"""Open local BLE GATT thermal sensor reference profiles."""


@dataclass(frozen=True)
class CoreTempReading:
    """Decoded greenTEG CORE BLE GATT measurement and advisory thermal flags.

    Attributes
    ----------
    core_temp_c : float | None
        Core body temperature in degrees Celsius within ``[30.0, 44.0]``, or
        ``None`` when the packet carries the ``0x7FFF`` 'Data not available' sentinel.
    skin_temp_c : float | None
        Optional surface skin temperature in degrees Celsius within ``[15.0, 45.0]``,
        or ``None`` when absent or equal to ``0x7FFF``.
    core_reserved : int | None
        Optional signed 16-bit vendor-reserved field when flag bit 1 is set.
    quality_index : int | None
        Data quality grade in ``[0, 4]``, or ``None`` when Quality & State is absent
        or reports ``7`` ('not_available').
    quality_label : str | None
        Human-readable quality label (``"invalid"``, ``"poor"``, ``"fair"``, ``"good"``,
        ``"excellent"``, or ``"not_available"``) when flag bit 2 is set, else ``None``.
    heart_rate_state : int | None
        Two-bit heart-rate pairing state from bits 4–5 of the Quality & State byte
        when flag bit 2 is set, else ``None``.
    heart_rate_bpm : int | None
        Optional 8-bit heart rate in beats per minute when flag bit 4 is set.
    heat_strain_index : float | None
        Optional Heat Strain Index in arbitrary units (``0.1 a.u.`` resolution)
        when flag bit 5 is set.
    source_unit : Literal["Cel", "[degF]"]
        Original wire temperature unit declared by flags bit 3.
    hyperthermia_alert : bool
        ``True`` when ``core_temp_c`` is available and ``>= 38.5 °C``.
    hypothermia_alert : bool
        ``True`` when ``core_temp_c`` is available and ``<= 35.0 °C``.
    """

    core_temp_c: float | None
    skin_temp_c: float | None
    core_reserved: int | None
    quality_index: int | None
    quality_label: str | None
    heart_rate_state: int | None
    heart_rate_bpm: int | None
    heat_strain_index: float | None
    source_unit: Literal["Cel", "[degF]"]
    hyperthermia_alert: bool
    hypothermia_alert: bool


def _raw_temp_to_celsius(raw: int, *, is_fahrenheit: bool) -> float:
    """Convert a scaled ``0.01 °C`` or ``0.01 °F`` SINT16 reading to degrees Celsius."""
    scaled = raw * 0.01
    if is_fahrenheit:
        return (scaled - 32.0) * 5.0 / 9.0
    return scaled


def parse_greenteg_core_gatt(payload: bytes | bytearray) -> CoreTempReading:
    """Decode one greenTEG CORE BLE GATT Core Body Temperature packet (Spec V2.2).

    Binary layout (little-endian, Table 2 & Table 3):

    - byte 0: ``Flags`` (bit 0 skin temperature, bit 1 core reserved, bit 2 quality &
      state, bit 3 temperature unit ``0=°C / 1=°F``, bit 4 heart rate, bit 5 heat
      strain index, bits 6–7 reserved and required to be ``0``)
    - bytes 1..2: mandatory ``SINT16`` core body temperature (``0.01 °C`` or ``0.01 °F``;
      ``0x7FFF`` denotes 'Data not available')
    - optional ``SINT16`` skin temperature (if bit 0 set)
    - optional ``SINT16`` core reserved (if bit 1 set)
    - optional ``UINT8`` quality & state (if bit 2 set; bits 0–2 quality in
      ``{0..4, 7}``, bit 3 reserved ``0``, bits 4–5 HR state, bits 6–7 reserved ``0``)
    - optional ``UINT8`` heart rate in BPM (if bit 4 set)
    - optional ``UINT8`` heat strain index in ``0.1 a.u.`` (if bit 5 set)

    Parameters
    ----------
    payload : bytes | bytearray
        Raw BLE GATT notification bytes matching the exact length implied by ``Flags``.

    Returns
    -------
    CoreTempReading
        Validated core/skin temperatures (converted to Celsius), quality/state fields,
        optional heart rate and heat strain index, and advisory thermal alerts.

    Raises
    ------
    ValueError
        When ``payload`` is truncated, carries trailing bytes, sets reserved flag or
        quality bits, uses an unassigned quality code (5 or 6), or breaches
        physiological temperature bounds.
    """
    if len(payload) < 3:
        raise ValueError("greenTEG CORE GATT payload requires at least 3 bytes.")

    flags = payload[0]
    if flags & _FLAG_RESERVED_MASK:
        raise ValueError("greenTEG CORE GATT reserved flags bits 6–7 must be 0.")

    has_skin = bool(flags & _FLAG_SKIN_TEMP)
    has_reserved = bool(flags & _FLAG_CORE_RESERVED)
    has_qs = bool(flags & _FLAG_QUALITY_AND_STATE)
    is_fahrenheit = bool(flags & _FLAG_UNIT_FAHRENHEIT)
    has_hr = bool(flags & _FLAG_HEART_RATE)
    has_hsi = bool(flags & _FLAG_HEAT_STRAIN_INDEX)

    expected_len = (
        3
        + (2 if has_skin else 0)
        + (2 if has_reserved else 0)
        + (1 if has_qs else 0)
        + (1 if has_hr else 0)
        + (1 if has_hsi else 0)
    )
    if len(payload) != expected_len:
        raise ValueError(
            f"greenTEG CORE GATT payload length {len(payload)} does not match "
            f"expected {expected_len} bytes for flags 0x{flags:02x}."
        )

    (core_raw,) = struct.unpack_from("<h", payload, 1)
    core_c: float | None
    if core_raw == CORE_DATA_NOT_AVAILABLE:
        core_c = None
    else:
        core_c = _raw_temp_to_celsius(core_raw, is_fahrenheit=is_fahrenheit)
        if not (MIN_CORE_TEMP_C <= core_c <= MAX_CORE_TEMP_C):
            raise ValueError("Core body temperature lies outside [30.0, 44.0] °C.")

    offset = 3
    skin_c: float | None = None
    if has_skin:
        (skin_raw,) = struct.unpack_from("<h", payload, offset)
        offset += 2
        if skin_raw != CORE_DATA_NOT_AVAILABLE:
            skin_c = _raw_temp_to_celsius(skin_raw, is_fahrenheit=is_fahrenheit)
            if not (MIN_SKIN_TEMP_C <= skin_c <= MAX_SKIN_TEMP_C):
                raise ValueError("Skin temperature lies outside [15.0, 45.0] °C.")

    core_reserved: int | None = None
    if has_reserved:
        (core_reserved,) = struct.unpack_from("<h", payload, offset)
        offset += 2

    quality_index: int | None = None
    quality_label: str | None = None
    heart_rate_state: int | None = None
    if has_qs:
        qs_byte = int(payload[offset])
        offset += 1
        if qs_byte & (_QS_RESERVED_BIT3 | _QS_RESERVED_HIGH_MASK):
            raise ValueError("greenTEG CORE Quality & State reserved bits (3, 6–7) must be 0.")
        q_code = qs_byte & _QS_QUALITY_MASK
        if q_code not in _CORE_QUALITY_LABELS:
            raise ValueError(f"Unassigned greenTEG CORE quality code {q_code} (expected 0–4 or 7).")
        quality_label = _CORE_QUALITY_LABELS[q_code]
        quality_index = None if q_code == 7 else q_code
        heart_rate_state = (qs_byte >> _QS_STATE_SHIFT) & _QS_STATE_MASK

    heart_rate_bpm: int | None = None
    if has_hr:
        heart_rate_bpm = int(payload[offset])
        offset += 1

    heat_strain_index: float | None = None
    if has_hsi:
        heat_strain_index = round(int(payload[offset]) * 0.1, 1)

    return CoreTempReading(
        core_temp_c=core_c,
        skin_temp_c=skin_c,
        core_reserved=core_reserved,
        quality_index=quality_index,
        quality_label=quality_label,
        heart_rate_state=heart_rate_state,
        heart_rate_bpm=heart_rate_bpm,
        heat_strain_index=heat_strain_index,
        source_unit="[degF]" if is_fahrenheit else "Cel",
        hyperthermia_alert=core_c is not None and core_c >= HYPERTHERMIA_ALERT_C,
        hypothermia_alert=core_c is not None and core_c <= HYPOTHERMIA_ALERT_C,
    )
