# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Polar PMD binary protocol codec
"""Polar Measurement Data (PMD) wire command builders and binary frame parsers.

This module provides byte-exact Python parity with the Chromium Web Bluetooth
driver in ``fluctara-app/src/lib/sensors/polar-pmd.ts``:

- Control-point command builders for Polar H10 ``130 Hz`` single-lead ECG,
  Polar Verity Sense ``55/135 Hz`` 4-channel optical PPG (with 1-byte
  ``CHANNELS`` setting ``0x04`` per Polar BLE SDK ``PmdSetting``), optical PPI,
  and 3-axis accelerometer (``25/50/52/100/200 Hz``).
- Binary notification parsers for ECG (``0x00``), uncompressed (``0x00``) and
  delta-compressed (``0x80``) 4-channel PPG, uncompressed (``0x00..0x02``) and
  delta-compressed (``0x80..0x82``) 3-axis ACC, and 6-byte optical PPI
  (``0x00``) carrying ``blockerBit``, ``skinContactStatus``, and
  ``skinContactSupported`` flags.

Causal ECG-derived respiration and ``fluctara.frame.v1`` builders live in
:mod:`fluctara.devices.wearables.polar_pmd_frames`.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Literal

POLAR_PMD_SERVICE_UUID = "fb005c80-02e7-f387-1cad-8acd2d8df0c8"
POLAR_PMD_CONTROL_POINT_UUID = "fb005c81-02e7-f387-1cad-8acd2d8df0c8"
POLAR_PMD_DATA_UUID = "fb005c82-02e7-f387-1cad-8acd2d8df0c8"

POLAR_PMD_TYPE_ECG: Literal[0] = 0x00
POLAR_PMD_TYPE_PPG: Literal[1] = 0x01
POLAR_PMD_TYPE_ACC: Literal[2] = 0x02
POLAR_PMD_TYPE_PPI: Literal[3] = 0x03

PolarPmdMeasurementType = Literal[0, 1, 2, 3]
PolarAccSampleRateHz = Literal[25, 50, 52, 100, 200]
PolarPpgSampleRateHz = Literal[28, 44, 55, 135, 176]

POLAR_ECG_SAMPLE_RATE_HZ = 130
POLAR_EDR_SAMPLE_RATE_HZ = 4
POLAR_VERITY_PPG_SAMPLE_RATE_HZ: PolarPpgSampleRateHz = 55
POLAR_VERITY_ACC_SAMPLE_RATE_HZ: PolarAccSampleRateHz = 52
#: Minimum conventional physiological inter-beat PPI artefact bound in milliseconds (240 bpm).
POLAR_PPI_MIN_PLAUSIBLE_MS = 250
#: Maximum conventional physiological inter-beat PPI artefact bound in milliseconds (30 bpm).
POLAR_PPI_MAX_PLAUSIBLE_MS = 2000

_POLAR_PMD_STATUS_NAMES: dict[int, str] = {
    0x00: "SUCCESS",
    0x01: "INVALID_OP_CODE",
    0x02: "INVALID_MEASUREMENT_TYPE",
    0x03: "NOT_SUPPORTED",
    0x04: "INVALID_LENGTH",
    0x05: "INVALID_PARAMETER",
    0x06: "ALREADY_IN_STATE",
    0x07: "INVALID_RESOLUTION",
    0x08: "INVALID_SAMPLE_RATE",
    0x09: "INVALID_RANGE",
    0x0A: "INVALID_MTU",
    0x0B: "INVALID_NUMBER_OF_CHANNELS",
    0x0C: "INVALID_STATE",
    0x0D: "DEVICE_IN_CHARGER",
}


@dataclass(frozen=True, slots=True)
class PolarPmdControlResponse:
    """Parsed Polar PMD Control Point response notification (``0xF0``)."""

    op_code: int
    measurement_type: int
    status: int
    ok: bool
    status_name: str


@dataclass(frozen=True, slots=True)
class ParsedPolarEcgFrame:
    """Decoded Polar H10 PMD single-lead ECG notification frame."""

    timestamp_ns: int
    sample_rate_hz: int
    samples_uv: tuple[int, ...]
    kind: Literal["ecg"] = "ecg"


@dataclass(frozen=True, slots=True)
class ParsedPolarAccFrame:
    """Decoded Polar PMD 3-axis accelerometer notification frame."""

    timestamp_ns: int
    sample_rate_hz: int
    axes_mg: tuple[tuple[int, ...], tuple[int, ...], tuple[int, ...]]
    kind: Literal["acc"] = "acc"


@dataclass(frozen=True, slots=True)
class ParsedPolarPpgFrame:
    """Decoded Polar Verity Sense 4-channel optical PPG notification frame."""

    timestamp_ns: int
    sample_rate_hz: int
    channels: tuple[tuple[int, ...], tuple[int, ...], tuple[int, ...], tuple[int, ...]]
    kind: Literal["ppg"] = "ppg"


@dataclass(frozen=True, slots=True)
class PolarPpiSample:
    """One decoded 6-byte Polar Verity Sense PMD optical PPI sample."""

    hr_bpm: int
    ppi_ms: int
    error_estimate_ms: int
    blocker: bool
    skin_contact_status: bool
    skin_contact_supported: bool
    valid: bool


@dataclass(frozen=True, slots=True)
class ParsedPolarPpiFrame:
    """Decoded Polar Verity Sense PMD optical PPI notification frame."""

    timestamp_ns: int
    samples: tuple[PolarPpiSample, ...]
    kind: Literal["ppi"] = "ppi"


ParsedPolarPmdFrame = (
    ParsedPolarEcgFrame | ParsedPolarAccFrame | ParsedPolarPpgFrame | ParsedPolarPpiFrame
)


def build_polar_start_ecg_command(
    sample_rate_hz: int = POLAR_ECG_SAMPLE_RATE_HZ,
    resolution_bits: int = 14,
) -> bytes:
    """Build the 10-byte Polar PMD command to start single-lead ECG streaming.

    Parameters
    ----------
    sample_rate_hz : int
        ECG sampling rate in hertz (defaults to ``130``).
    resolution_bits : int
        ADC sample resolution in bits (defaults to ``14``).

    Returns
    -------
    bytes
        Wire command ready to write to :data:`POLAR_PMD_CONTROL_POINT_UUID`.
    """
    return bytes(
        (
            0x02,
            POLAR_PMD_TYPE_ECG,
            0x00,
            0x01,
            sample_rate_hz & 0xFF,
            (sample_rate_hz >> 8) & 0xFF,
            0x01,
            0x01,
            resolution_bits & 0xFF,
            (resolution_bits >> 8) & 0xFF,
        )
    )


def build_polar_start_ppg_command(
    sample_rate_hz: PolarPpgSampleRateHz = POLAR_VERITY_PPG_SAMPLE_RATE_HZ,
    resolution_bits: int = 22,
    channels: int = 4,
) -> bytes:
    """Build the 13-byte Polar PMD command to start 4-channel optical PPG streaming.

    Setting ``0x04`` (``CHANNELS``) encodes a single unsigned byte per the Polar BLE SDK
    ``PmdSetting`` wire layout.

    Parameters
    ----------
    sample_rate_hz : PolarPpgSampleRateHz
        Optical PPG sampling rate in hertz (defaults to ``55``).
    resolution_bits : int
        Optical ADC resolution in bits (defaults to ``22``).
    channels : int
        Active optical channels (defaults to ``4``: ``ppg0``, ``ppg1``, ``ppg2``, ``ambient``).

    Returns
    -------
    bytes
        13-byte PMD Control Point start command.
    """
    return bytes(
        (
            0x02,
            POLAR_PMD_TYPE_PPG,
            0x00,
            0x01,
            sample_rate_hz & 0xFF,
            (sample_rate_hz >> 8) & 0xFF,
            0x01,
            0x01,
            resolution_bits & 0xFF,
            (resolution_bits >> 8) & 0xFF,
            0x04,
            0x01,
            channels & 0xFF,
        )
    )


def build_polar_start_acc_command(
    sample_rate_hz: PolarAccSampleRateHz = 50,
    range_g: Literal[2, 4, 8] = 8,
    resolution_bits: int = 16,
) -> bytes:
    """Build the 14-byte Polar PMD command to start 3-axis accelerometer streaming.

    Parameters
    ----------
    sample_rate_hz : PolarAccSampleRateHz
        Accelerometer sampling rate (``25 | 50 | 52 | 100 | 200`` Hz).
    range_g : Literal[2, 4, 8]
        Full-scale acceleration range in standard gravities.
    resolution_bits : int
        Sample resolution in bits (defaults to ``16``).

    Returns
    -------
    bytes
        14-byte PMD Control Point start command.
    """
    return bytes(
        (
            0x02,
            POLAR_PMD_TYPE_ACC,
            0x00,
            0x01,
            sample_rate_hz & 0xFF,
            (sample_rate_hz >> 8) & 0xFF,
            0x01,
            0x01,
            resolution_bits & 0xFF,
            (resolution_bits >> 8) & 0xFF,
            0x02,
            0x01,
            range_g & 0xFF,
            (range_g >> 8) & 0xFF,
        )
    )


def build_polar_start_ppi_command() -> bytes:
    r"""Build the 2-byte Polar PMD command to start optical PPI streaming.

    Returns
    -------
    bytes
        Two-byte command ``b"\x02\x03"``.
    """
    return bytes((0x02, POLAR_PMD_TYPE_PPI))


def build_polar_stop_command(measurement_type: PolarPmdMeasurementType) -> bytes:
    """Build the 2-byte Polar PMD command to stop an active measurement stream.

    Parameters
    ----------
    measurement_type : PolarPmdMeasurementType
        Stream type byte (``0x00`` ECG, ``0x01`` PPG, ``0x02`` ACC, ``0x03`` PPI).

    Returns
    -------
    bytes
        Two-byte stop command.
    """
    return bytes((0x03, measurement_type))


def parse_polar_pmd_control_response(
    data: bytes | bytearray | memoryview,
) -> PolarPmdControlResponse:
    """Parse a Polar PMD Control Point response notification (``0xF0``).

    Parameters
    ----------
    data : bytes | bytearray | memoryview
        Raw GATT notification bytes from :data:`POLAR_PMD_CONTROL_POINT_UUID`.

    Returns
    -------
    PolarPmdControlResponse
        Decoded control-point response.

    Raises
    ------
    ValueError
        If fewer than 4 bytes are present or byte 0 is not ``0xF0``.
    """
    view = memoryview(data)
    if len(view) < 4 or view[0] != 0xF0:
        raise ValueError("Invalid Polar PMD control-point response frame")
    op_code = int(view[1])
    measurement_type = int(view[2])
    status = int(view[3])
    return PolarPmdControlResponse(
        op_code=op_code,
        measurement_type=measurement_type,
        status=status,
        ok=status == 0x00,
        status_name=_POLAR_PMD_STATUS_NAMES.get(status, f"UNKNOWN_0x{status:x}"),
    )


def decode_signed_int24_le(data: bytes | bytearray | memoryview, offset: int) -> int:
    """Decode one little-endian signed 24-bit integer from ``data[offset:offset + 3]``.

    Parameters
    ----------
    data : bytes | bytearray | memoryview
        Source byte buffer.
    offset : int
        Byte offset of the least-significant byte.

    Returns
    -------
    int
        Decoded signed 24-bit integer in ``[-8388608, 8388607]``.
    """
    raw = data[offset] | (data[offset + 1] << 8) | (data[offset + 2] << 16)
    return raw - 0x1000000 if (raw & 0x800000) else raw


def _parse_polar_delta_channels(
    view: memoryview,
    start_offset: int,
    channel_count: int,
    ref_bytes_per_channel: Literal[2, 3],
    scale_factor: int,
    label: str,
) -> list[list[int]]:
    """Decode packed Polar sample deltas into scaled values for each channel."""
    out: list[list[int]] = [[] for _ in range(channel_count)]
    pos = start_offset
    ref_size = ref_bytes_per_channel * channel_count
    total_len = len(view)
    while pos < total_len:
        if pos + ref_size + 2 > total_len:
            raise ValueError(f"Polar PMD delta {label} frame truncated before delta header")
        cur: list[int] = []
        for c in range(channel_count):
            off = pos + c * ref_bytes_per_channel
            if ref_bytes_per_channel == 2:
                ref_val = int(struct.unpack_from("<h", view, off)[0])
            else:
                ref_val = decode_signed_int24_le(view, off)
            cur.append(ref_val)
            out[c].append(ref_val * scale_factor)
        pos += ref_size

        delta_bits = int(view[pos])
        sample_count = int(view[pos + 1])
        pos += 2
        if delta_bits == 0 or delta_bits > 24:
            raise ValueError(f"Polar PMD delta {label} invalid bit width {delta_bits}")
        total_bytes = (sample_count * channel_count * delta_bits + 7) // 8
        if pos + total_bytes > total_len:
            raise ValueError(f"Polar PMD delta {label} bitstream truncated")

        bit_cursor = 0
        sign_bit = 1 << (delta_bits - 1)
        full_mod = 1 << delta_bits
        for _ in range(sample_count):
            for c in range(channel_count):
                acc = 0
                for b in range(delta_bits):
                    byte_idx = pos + (bit_cursor >> 3)
                    bit = (view[byte_idx] >> (bit_cursor & 7)) & 1
                    acc |= bit << b
                    bit_cursor += 1
                delta = acc - full_mod if (acc & sign_bit) else acc
                cur[c] += delta
                out[c].append(cur[c] * scale_factor)
        pos += total_bytes
    return out


def parse_polar_pmd_frame(
    data: bytes | bytearray | memoryview,
    *,
    acc_sample_rate_hz: PolarAccSampleRateHz = 50,
    acc_factor: int = 1,
    ppg_sample_rate_hz: PolarPpgSampleRateHz = POLAR_VERITY_PPG_SAMPLE_RATE_HZ,
    ppg_factor: int = 1,
) -> ParsedPolarPmdFrame:
    """Parse a binary Polar PMD notification frame (ECG, PPG, ACC, or PPI).

    Parameters
    ----------
    data : bytes | bytearray | memoryview
        Raw GATT notification bytes from :data:`POLAR_PMD_DATA_UUID`.
    acc_sample_rate_hz : PolarAccSampleRateHz
        Configured accelerometer rate in hertz (defaults to ``50``).
    acc_factor : int
        Scale factor applied to delta-compressed ACC type ``0x80`` samples.
    ppg_sample_rate_hz : PolarPpgSampleRateHz
        Configured optical PPG rate in hertz (defaults to ``55``).
    ppg_factor : int
        Scale factor applied to optical PPG samples.

    Returns
    -------
    ParsedPolarPmdFrame
        Decoded ECG, PPG, ACC, or PPI notification frame.

    Raises
    ------
    ValueError
        If the packet is truncated, misaligned, or carries an unsupported type.
    """
    view = memoryview(data)
    if len(view) < 10:
        raise ValueError("Polar PMD frame must be at least 10 bytes")
    measurement_type = int(view[0])
    timestamp_ns = int(struct.unpack_from("<Q", view, 1)[0])
    frame_type = int(view[9])
    payload_len = len(view) - 10

    if measurement_type == POLAR_PMD_TYPE_ECG:
        if frame_type != 0x00:
            raise ValueError(f"Unsupported Polar PMD ECG frame type 0x{frame_type:x}")
        if payload_len == 0 or payload_len % 3 != 0:
            raise ValueError("Polar PMD ECG payload length must be a positive multiple of 3 bytes")
        samples_uv = tuple(decode_signed_int24_le(view, off) for off in range(10, len(view), 3))
        return ParsedPolarEcgFrame(
            timestamp_ns=timestamp_ns,
            sample_rate_hz=POLAR_ECG_SAMPLE_RATE_HZ,
            samples_uv=samples_uv,
        )

    if measurement_type == POLAR_PMD_TYPE_PPG:
        if frame_type == 0x80:
            ch = _parse_polar_delta_channels(view, 10, 4, 3, ppg_factor, "PPG")
            return ParsedPolarPpgFrame(
                timestamp_ns=timestamp_ns,
                sample_rate_hz=ppg_sample_rate_hz,
                channels=(tuple(ch[0]), tuple(ch[1]), tuple(ch[2]), tuple(ch[3])),
            )
        if frame_type != 0x00:
            raise ValueError(f"Unsupported Polar PMD PPG frame type 0x{frame_type:x}")
        if payload_len == 0 or payload_len % 12 != 0:
            raise ValueError("Polar PMD PPG payload length must be a positive multiple of 12 bytes")
        c0: list[int] = []
        c1: list[int] = []
        c2: list[int] = []
        amb: list[int] = []
        for off in range(10, len(view), 12):
            c0.append(decode_signed_int24_le(view, off) * ppg_factor)
            c1.append(decode_signed_int24_le(view, off + 3) * ppg_factor)
            c2.append(decode_signed_int24_le(view, off + 6) * ppg_factor)
            amb.append(decode_signed_int24_le(view, off + 9) * ppg_factor)
        return ParsedPolarPpgFrame(
            timestamp_ns=timestamp_ns,
            sample_rate_hz=ppg_sample_rate_hz,
            channels=(tuple(c0), tuple(c1), tuple(c2), tuple(amb)),
        )

    if measurement_type == POLAR_PMD_TYPE_ACC:
        is_delta = bool(frame_type & 0x80)
        base_type = frame_type & 0x7F
        if base_type > 2:
            raise ValueError(f"Unsupported Polar PMD ACC frame type 0x{frame_type:x}")
        if is_delta:
            ref_bytes: Literal[2, 3] = 3 if base_type == 2 else 2
            scale = acc_factor if base_type == 0 else 1
            ch = _parse_polar_delta_channels(view, 10, 3, ref_bytes, scale, "ACC")
            return ParsedPolarAccFrame(
                timestamp_ns=timestamp_ns,
                sample_rate_hz=acc_sample_rate_hz,
                axes_mg=(tuple(ch[0]), tuple(ch[1]), tuple(ch[2])),
            )
        bytes_per_axis = base_type + 1
        stride = bytes_per_axis * 3
        if payload_len == 0 or payload_len % stride != 0:
            raise ValueError(
                "Polar PMD ACC payload length does not align with 3-axis sample stride"
            )
        xs: list[int] = []
        ys: list[int] = []
        zs: list[int] = []
        for off in range(10, len(view), stride):
            if bytes_per_axis == 1:
                x, y, z = struct.unpack_from("<bbb", view, off)
                xs.append(int(x))
                ys.append(int(y))
                zs.append(int(z))
            elif bytes_per_axis == 2:
                x, y, z = struct.unpack_from("<hhh", view, off)
                xs.append(int(x))
                ys.append(int(y))
                zs.append(int(z))
            else:
                xs.append(decode_signed_int24_le(view, off))
                ys.append(decode_signed_int24_le(view, off + 3))
                zs.append(decode_signed_int24_le(view, off + 6))
        return ParsedPolarAccFrame(
            timestamp_ns=timestamp_ns,
            sample_rate_hz=acc_sample_rate_hz,
            axes_mg=(tuple(xs), tuple(ys), tuple(zs)),
        )

    if measurement_type == POLAR_PMD_TYPE_PPI:
        if frame_type != 0x00:
            raise ValueError(f"Unsupported Polar PMD PPI frame type 0x{frame_type:x}")
        if payload_len == 0 or payload_len % 6 != 0:
            raise ValueError("Polar PMD PPI payload length must be a positive multiple of 6 bytes")
        ppi_samples: list[PolarPpiSample] = []
        for off in range(10, len(view), 6):
            hr_bpm, ppi_ms, err_ms, flags = struct.unpack_from("<BHHB", view, off)
            blocker = bool(flags & 0x01)
            skin_status = bool(flags & 0x02)
            skin_supported = bool(flags & 0x04)
            plausible = POLAR_PPI_MIN_PLAUSIBLE_MS <= int(ppi_ms) <= POLAR_PPI_MAX_PLAUSIBLE_MS
            valid = (not blocker) and ((not skin_supported) or skin_status) and plausible
            ppi_samples.append(
                PolarPpiSample(
                    hr_bpm=int(hr_bpm),
                    ppi_ms=int(ppi_ms),
                    error_estimate_ms=int(err_ms),
                    blocker=blocker,
                    skin_contact_status=skin_status,
                    skin_contact_supported=skin_supported,
                    valid=valid,
                )
            )
        return ParsedPolarPpiFrame(timestamp_ns=timestamp_ns, samples=tuple(ppi_samples))

    raise ValueError(f"Unsupported Polar PMD measurement type 0x{measurement_type:x}")
