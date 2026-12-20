# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Movesense GATT SensorData Protocol (GSP)
"""Movesense HR2 and Flash open BLE GATT SensorData Protocol (GSP) codec.

Implements command framing, multi-packet BLE notification reassembly, and
little-endian binary payload parsers for the Movesense ``gatt_sensordata_app``
GATT service (``34802252-7185-4d5d-b431-630e7050e8f0``):

* Single-lead ECG (``/Meas/ECG/{125|128|200|250|256|500}`` raw signed 32-bit
  ADC ticks scaled at ``0.3814697265625 uV/LSB`` from the MAX30003 gain
  equation ``1000 / (2**17 * 20) mV/LSB``, and ``/Meas/ECG/{rate}/mV`` in
  32-bit floats scaled to microvolts).
* Heart rate and beat-to-beat RR intervals (``/Meas/HR``: ``float32`` average
  BPM plus zero or more ``uint16`` RR intervals in milliseconds).
* Nine-axis IMU (``/Meas/IMU9/{13|26|52|104|208}``: ``uint32`` timestamp in
  milliseconds followed by Movesense Whiteboard ``IMU9Data`` contiguous
  ``FloatVector3D`` arrays for accelerometer in ``m/s2``, gyroscope in
  ``deg/s``, and magnetometer in ``uT``).
* Surface temperature (``/Meas/Temp``: ``uint32`` timestamp in milliseconds
  and ``float32`` Kelvin converted via ``Cel = K − 273.15``).

All parsers fail closed on malformed headers, orphan ``DATA_PART2`` fragments,
truncated or trailing bytes, non-finite IEEE-754 floats, or unsupported sample
rates.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass

#: Movesense GATT SensorData Protocol primary service UUID.
MOVESENSE_GSP_SERVICE_UUID = "34802252-7185-4d5d-b431-630e7050e8f0"

#: Movesense GSP client command write characteristic UUID.
MOVESENSE_GSP_WRITE_UUID = "34800001-7185-4d5d-b431-630e7050e8f0"

#: Movesense GSP server data and command-response notify characteristic UUID.
MOVESENSE_GSP_NOTIFY_UUID = "34800002-7185-4d5d-b431-630e7050e8f0"

#: Client write opcode for the GSP HELLO handshake.
MOVESENSE_CMD_HELLO = 0x00

#: Client write opcode to subscribe to a Whiteboard resource path.
MOVESENSE_CMD_SUBSCRIBE = 0x01

#: Client write opcode to unsubscribe a previously opened client reference.
MOVESENSE_CMD_UNSUBSCRIBE = 0x02

#: Server notification packet type carrying a command acknowledgement.
MOVESENSE_RESP_COMMAND_RESPONSE = 0x01

#: Server notification packet type carrying the first (or sole) data packet.
MOVESENSE_RESP_DATA = 0x02

#: Server notification packet type carrying a BLE MTU continuation fragment.
MOVESENSE_RESP_DATA_PART2 = 0x03

#: Documented Movesense ``/Meas/ECG/{rate}`` sampling rates in hertz.
MOVESENSE_ECG_RATES_HZ: frozenset[int] = frozenset({125, 128, 200, 250, 256, 500})

#: Documented Movesense ``/Meas/IMU9/{rate}`` sampling rates in hertz.
MOVESENSE_IMU9_RATES_HZ: frozenset[int] = frozenset({13, 26, 52, 104, 208})

#: Exact raw MAX30003 ECG ADC scale factor in microvolts per LSB
#: (``1000 / (2**17 * 20) mV/LSB = 0.3814697265625 uV/LSB``).
MOVESENSE_ECG_RAW_UV_PER_LSB: float = 1_000_000.0 / (131_072.0 * 20.0)

#: Offset subtracted from Kelvin readings to produce degrees Celsius.
MOVESENSE_KELVIN_OFFSET: float = 273.15

#: Maximum supported client-reference identifier in a 1-byte GSP header.
_MAX_CLIENT_REF = 255

#: Maximum permitted ASCII byte length of a Movesense resource subscription path.
_MAX_RESOURCE_PATH_LEN = 128

#: Maximum physiological heart-rate bound accepted from ``/Meas/HR`` payloads.
_MAX_HR_BPM = 300.0


class MovesenseProtocolError(ValueError):
    """Raised when a Movesense GSP command, notification, or payload is invalid."""


@dataclass(frozen=True)
class MovesenseCommandResponse:
    """Decoded server acknowledgement packet (``packet_type == 0x01``).

    Attributes
    ----------
    client_ref : int
        Client reference identifier echoed by the sensor (``1..255``).
    status_code : int
        Raw 8-bit status byte returned by the firmware (``0`` signals success).
    extra : bytes
        Optional trailing firmware payload bytes following the status byte.
    """

    client_ref: int
    status_code: int
    extra: bytes

    @property
    def ok(self) -> bool:
        """Return ``True`` when the firmware reported status code ``0``."""
        return self.status_code == 0


@dataclass(frozen=True)
class MovesenseGspPacket:
    """Reassembled Movesense GSP notification packet.

    Attributes
    ----------
    packet_type : int
        Notification discriminator (``MOVESENSE_RESP_COMMAND_RESPONSE`` or
        ``MOVESENSE_RESP_DATA``).
    client_ref : int
        Client reference identifier in ``1..255``.
    payload : bytes
        Complete binary payload following the 2-byte GSP notification header.
    """

    packet_type: int
    client_ref: int
    payload: bytes


@dataclass(frozen=True)
class MovesenseEcgBatch:
    """Decoded ``/Meas/ECG/{rate}`` or ``/Meas/ECG/{rate}/mV`` sample batch.

    Attributes
    ----------
    timestamp_ms : int
        Device relative millisecond counter carried by the packet header.
    sample_rate_hz : int
        Nominal ECG sampling rate in hertz from ``MOVESENSE_ECG_RATES_HZ``.
    samples_uv : tuple[float, ...]
        Single-lead ECG samples converted into microvolts (``uV``).
    source_millivolts : bool
        ``True`` when decoded from ``/Meas/ECG/{rate}/mV`` floats; ``False``
        when scaled from raw signed 32-bit MAX30003 ADC ticks.
    """

    timestamp_ms: int
    sample_rate_hz: int
    samples_uv: tuple[float, ...]
    source_millivolts: bool


@dataclass(frozen=True)
class MovesenseHrSample:
    """Decoded ``/Meas/HR`` average BPM and beat-to-beat RR interval notification.

    Attributes
    ----------
    average_bpm : float
        Sensor-computed average heart rate in beats per minute.
    rr_ms : tuple[int, ...]
        Zero or more beat-to-beat RR intervals in milliseconds.
    """

    average_bpm: float
    rr_ms: tuple[int, ...]


@dataclass(frozen=True)
class MovesenseImu9Batch:
    """Decoded ``/Meas/IMU9/{rate}`` nine-axis inertial sample batch.

    Attributes
    ----------
    timestamp_ms : int
        Device relative millisecond counter carried by the packet header.
    sample_rate_hz : int
        Nominal IMU9 sampling rate in hertz from ``MOVESENSE_IMU9_RATES_HZ``.
    acc_m_s2 : tuple[tuple[float, float, float], ...]
        Triaxial linear acceleration samples ``(x, y, z)`` in ``m/s2``.
    gyro_deg_s : tuple[tuple[float, float, float], ...]
        Triaxial angular velocity samples ``(x, y, z)`` in ``deg/s``.
    mag_ut : tuple[tuple[float, float, float], ...]
        Triaxial magnetic flux density samples ``(x, y, z)`` in ``uT``.
    """

    timestamp_ms: int
    sample_rate_hz: int
    acc_m_s2: tuple[tuple[float, float, float], ...]
    gyro_deg_s: tuple[tuple[float, float, float], ...]
    mag_ut: tuple[tuple[float, float, float], ...]


@dataclass(frozen=True)
class MovesenseTempSample:
    """Decoded ``/Meas/Temp`` temperature sample.

    Attributes
    ----------
    timestamp_ms : int
        Device relative millisecond counter carried by the packet header.
    kelvin : float
        Raw finite sensor reading in kelvin.
    celsius : float
        Temperature converted to degrees Celsius (``kelvin − 273.15``).
    """

    timestamp_ms: int
    kelvin: float
    celsius: float


def _validate_client_ref(client_ref: int) -> int:
    """Validate a 1-byte Movesense GSP client reference in ``1..255``."""
    if isinstance(client_ref, bool) or not (1 <= client_ref <= _MAX_CLIENT_REF):
        raise MovesenseProtocolError(f"client_ref must be an integer in 1..{_MAX_CLIENT_REF}")
    return client_ref


def _validate_resource_path(resource_path: str) -> bytes:
    """Validate and ASCII-encode a Movesense Whiteboard resource path."""
    cleaned = resource_path.strip()
    if not cleaned:
        raise MovesenseProtocolError("Movesense resource path must not be empty")
    if not (cleaned.startswith("/") or cleaned.startswith("Meas/")):
        raise MovesenseProtocolError("Movesense resource path must start with '/' or 'Meas/'")
    if any(ord(ch) < 0x20 or ord(ch) >= 0x7F for ch in cleaned):
        raise MovesenseProtocolError("Movesense resource path must be printable ASCII")
    encoded = cleaned.encode("ascii")
    if len(encoded) > _MAX_RESOURCE_PATH_LEN:
        raise MovesenseProtocolError(
            f"Movesense resource path exceeds {_MAX_RESOURCE_PATH_LEN} bytes"
        )
    return encoded


def build_movesense_hello_command(client_ref: int = 1) -> bytes:
    """Build a GSP ``HELLO`` command (``[0x00, client_ref]``).

    Parameters
    ----------
    client_ref : int
        Client reference identifier in ``1..255``.
        Defaults to ``1``.

    Returns
    -------
    bytes
        Two-byte write payload for ``MOVESENSE_GSP_WRITE_UUID``.
    """
    ref = _validate_client_ref(client_ref)
    return bytes((MOVESENSE_CMD_HELLO, ref))


def build_movesense_subscribe_command(client_ref: int, resource_path: str) -> bytes:
    """Build a GSP ``SUBSCRIBE`` command for ``resource_path``.

    Parameters
    ----------
    client_ref : int
        Client reference identifier in ``1..255`` bound to this stream.
    resource_path : str
        Printable ASCII Whiteboard path such as ``"/Meas/ECG/250"``,
        ``"/Meas/HR"``, ``"/Meas/IMU9/52"``, or ``"/Meas/Temp"``.

    Returns
    -------
    bytes
        Wire command ``[0x01, client_ref, *ascii_path]``.
    """
    ref = _validate_client_ref(client_ref)
    encoded_path = _validate_resource_path(resource_path)
    return bytes((MOVESENSE_CMD_SUBSCRIBE, ref)) + encoded_path


def build_movesense_unsubscribe_command(client_ref: int) -> bytes:
    """Build a GSP ``UNSUBSCRIBE`` command (``[0x02, client_ref]``).

    Parameters
    ----------
    client_ref : int
        Active client reference identifier in ``1..255``.

    Returns
    -------
    bytes
        Two-byte write payload releasing the subscription on the sensor.
    """
    ref = _validate_client_ref(client_ref)
    return bytes((MOVESENSE_CMD_UNSUBSCRIBE, ref))


def parse_movesense_command_response(
    packet: bytes | bytearray | memoryview,
) -> MovesenseCommandResponse:
    """Decode a GSP ``COMMAND_RESPONSE`` (``0x01``) notification.

    Parameters
    ----------
    packet : bytes | bytearray | memoryview
        Raw GATT notification bytes received from ``MOVESENSE_GSP_NOTIFY_UUID``.

    Returns
    -------
    MovesenseCommandResponse
        Parsed client reference, status code, and any trailing response bytes.

    Raises
    ------
    MovesenseProtocolError
        The packet does not encode a command response.
    """
    raw = bytes(packet)
    if len(raw) < 3:
        raise MovesenseProtocolError("COMMAND_RESPONSE notification requires at least 3 bytes")
    if raw[0] != MOVESENSE_RESP_COMMAND_RESPONSE:
        raise MovesenseProtocolError(f"expected COMMAND_RESPONSE (0x01), received 0x{raw[0]:02x}")
    ref = _validate_client_ref(raw[1])
    return MovesenseCommandResponse(client_ref=ref, status_code=raw[2], extra=raw[3:])


class MovesenseGspReassembler:
    """Stateful BLE notification reassembler for Movesense GSP streams.

    When a Movesense Whiteboard payload exceeds the BLE ATT MTU, the firmware
    transmits the first chunk with packet type ``0x02`` (``DATA``) followed by
    one or more continuation chunks with packet type ``0x03`` (``DATA_PART2``)
    carrying the same ``client_ref``. Registering the expected minimum payload
    size for a ``client_ref`` (or supplying ``expected_payload_len`` to
    :meth:`feed`) holds fragmented ``DATA`` chunks until complete and refuses
    orphan ``DATA_PART2`` chunks or oversized buffers fail closed.
    """

    def __init__(self, *, max_reassembled_bytes: int = 2048) -> None:
        """Initialise the reassembler with a hard upper byte ceiling."""
        if isinstance(max_reassembled_bytes, bool) or max_reassembled_bytes < 8:
            raise MovesenseProtocolError("max_reassembled_bytes must be an integer >= 8")
        self._max_bytes = max_reassembled_bytes
        self._expected: dict[int, int] = {}
        self._buffers: dict[int, bytearray] = {}
        self._targets: dict[int, int] = {}

    def register_expected_bytes(self, client_ref: int, expected_bytes: int) -> None:
        """Register the minimum reassembled payload length for ``client_ref``."""
        ref = _validate_client_ref(client_ref)
        if isinstance(expected_bytes, bool) or not (1 <= expected_bytes <= self._max_bytes):
            raise MovesenseProtocolError(f"expected_bytes must be in 1..{self._max_bytes}")
        self._expected[ref] = expected_bytes

    def clear(self, client_ref: int | None = None) -> None:
        """Discard partial buffers for one ``client_ref`` or for all streams."""
        if client_ref is None:
            self._buffers.clear()
            self._targets.clear()
            return
        ref = _validate_client_ref(client_ref)
        self._buffers.pop(ref, None)
        self._targets.pop(ref, None)

    def feed(
        self,
        notification: bytes | bytearray | memoryview,
        *,
        expected_payload_len: int | None = None,
    ) -> MovesenseGspPacket | None:
        """Consume one raw GATT notification and return a complete packet when ready.

        Parameters
        ----------
        notification : bytes | bytearray | memoryview
            Raw bytes emitted by ``MOVESENSE_GSP_NOTIFY_UUID``.
        expected_payload_len : int | None
            Optional per-call minimum payload length override used to buffer
            multi-packet ``DATA`` + ``DATA_PART2`` transfers.
            Defaults to ``None``.

        Returns
        -------
        MovesenseGspPacket | None
            Complete packet when ready, or ``None`` while waiting for
            remaining ``DATA_PART2`` continuation notifications.

        Raises
        ------
        MovesenseProtocolError
            The packet type or sequence is invalid for GSP reassembly.
        """
        raw = bytes(notification)
        if len(raw) < 2:
            raise MovesenseProtocolError("GSP notification requires at least 2 header bytes")
        ptype = raw[0]
        ref = _validate_client_ref(raw[1])
        body = raw[2:]
        if not body:
            raise MovesenseProtocolError("GSP notification payload must not be empty")

        if ptype == MOVESENSE_RESP_COMMAND_RESPONSE:
            self._buffers.pop(ref, None)
            self._targets.pop(ref, None)
            return MovesenseGspPacket(packet_type=ptype, client_ref=ref, payload=body)

        if ptype == MOVESENSE_RESP_DATA:
            target = (
                expected_payload_len
                if expected_payload_len is not None
                else self._expected.get(ref)
            )
            if target is not None and (
                isinstance(target, bool) or not (1 <= target <= self._max_bytes)
            ):
                raise MovesenseProtocolError(
                    f"expected_payload_len must be in 1..{self._max_bytes}"
                )
            if len(body) > self._max_bytes:
                raise MovesenseProtocolError(
                    f"GSP DATA payload ({len(body)} bytes) exceeds max {self._max_bytes}"
                )
            if target is not None and len(body) < target:
                self._buffers[ref] = bytearray(body)
                self._targets[ref] = target
                return None
            self._buffers.pop(ref, None)
            self._targets.pop(ref, None)
            return MovesenseGspPacket(packet_type=MOVESENSE_RESP_DATA, client_ref=ref, payload=body)

        if ptype == MOVESENSE_RESP_DATA_PART2:
            buf = self._buffers.get(ref)
            if buf is None:
                raise MovesenseProtocolError(
                    f"orphan DATA_PART2 fragment for client_ref={ref} without preceding DATA head"
                )
            if len(buf) + len(body) > self._max_bytes:
                self._buffers.pop(ref, None)
                self._targets.pop(ref, None)
                raise MovesenseProtocolError(
                    f"reassembled GSP payload exceeds max {self._max_bytes} bytes"
                )
            buf.extend(body)
            target = self._targets[ref]
            if len(buf) >= target:
                completed = bytes(buf)
                self._buffers.pop(ref, None)
                self._targets.pop(ref, None)
                return MovesenseGspPacket(
                    packet_type=MOVESENSE_RESP_DATA,
                    client_ref=ref,
                    payload=completed,
                )
            return None

        raise MovesenseProtocolError(f"unsupported Movesense GSP packet type 0x{ptype:02x}")


def _require_finite_float(value: float, label: str) -> float:
    """Reject NaN and infinite floating-point sample values fail closed."""
    if not math.isfinite(value):
        raise MovesenseProtocolError(f"non-finite floating-point value in {label}")
    return value


def parse_movesense_ecg_payload(
    payload: bytes | bytearray | memoryview,
    *,
    sample_rate_hz: int = 250,
    millivolts: bool = False,
) -> MovesenseEcgBatch:
    """Parse a Movesense ``/Meas/ECG/{rate}`` or ``/Meas/ECG/{rate}/mV`` payload.

    Parameters
    ----------
    payload : bytes | bytearray | memoryview
        Reassembled GSP data payload (excluding the 2-byte GSP header).
    sample_rate_hz : int
        Subscribed ECG sampling rate from ``MOVESENSE_ECG_RATES_HZ``.
        Defaults to ``250``.
    millivolts : bool
        Set ``True`` when decoding ``/Meas/ECG/{rate}/mV`` IEEE-754 ``float32``
        millivolt samples; leave ``False`` for raw signed 32-bit MAX30003 ADC
        ticks scaled by ``MOVESENSE_ECG_RAW_UV_PER_LSB``.
        Defaults to ``False``.

    Returns
    -------
    MovesenseEcgBatch
        Decoded device timestamp and microvolt samples.

    Raises
    ------
    MovesenseProtocolError
        The payload does not encode a supported ECG packet.
    """
    if isinstance(sample_rate_hz, bool) or sample_rate_hz not in MOVESENSE_ECG_RATES_HZ:
        raise MovesenseProtocolError(f"unsupported Movesense ECG sample rate {sample_rate_hz} Hz")
    raw = bytes(payload)
    if len(raw) < 8 or (len(raw) - 4) % 4 != 0:
        raise MovesenseProtocolError(
            "Movesense ECG payload requires a 4-byte timestamp and >= 1 four-byte sample"
        )
    (timestamp_ms,) = struct.unpack_from("<I", raw, 0)
    count = (len(raw) - 4) // 4
    if millivolts:
        raw_mv = struct.unpack_from(f"<{count}f", raw, 4)
        samples_uv = tuple(_require_finite_float(mv, "ECG mV sample") * 1000.0 for mv in raw_mv)
    else:
        raw_ticks = struct.unpack_from(f"<{count}i", raw, 4)
        samples_uv = tuple(tick * MOVESENSE_ECG_RAW_UV_PER_LSB for tick in raw_ticks)
    return MovesenseEcgBatch(
        timestamp_ms=timestamp_ms,
        sample_rate_hz=sample_rate_hz,
        samples_uv=samples_uv,
        source_millivolts=millivolts,
    )


def parse_movesense_hr_payload(
    payload: bytes | bytearray | memoryview,
) -> MovesenseHrSample:
    """Parse a Movesense ``/Meas/HR`` notification payload.

    Wire layout: ``float32le`` ``average`` BPM followed by zero or more
    ``uint16le`` beat-to-beat RR intervals in milliseconds.
    """
    raw = bytes(payload)
    if len(raw) < 4 or (len(raw) - 4) % 2 != 0:
        raise MovesenseProtocolError(
            "Movesense HR payload requires a 4-byte float32 BPM and whole uint16 RR values"
        )
    (average_bpm,) = struct.unpack_from("<f", raw, 0)
    average_bpm = _require_finite_float(average_bpm, "HR average BPM")
    if average_bpm <= 0.0 or average_bpm > _MAX_HR_BPM:
        raise MovesenseProtocolError(
            f"Movesense HR average BPM out of valid range (0, {_MAX_HR_BPM}]: {average_bpm}"
        )
    rr_count = (len(raw) - 4) // 2
    rr_ms = struct.unpack_from(f"<{rr_count}H", raw, 4) if rr_count > 0 else ()
    if any(rr == 0 for rr in rr_ms):
        raise MovesenseProtocolError("Movesense HR RR interval must be strictly positive")
    return MovesenseHrSample(average_bpm=average_bpm, rr_ms=rr_ms)


def parse_movesense_imu9_payload(
    payload: bytes | bytearray | memoryview,
    *,
    sample_rate_hz: int = 52,
) -> MovesenseImu9Batch:
    """Parse a Movesense ``/Meas/IMU9/{rate}`` payload in Whiteboard array order.

    Wire layout from ``MovesenseCoreLib`` ``IMU9Data``: ``uint32le`` timestamp
    in milliseconds followed by ``N`` ``FloatVector3D`` accelerometer vectors
    (``m/s2``), then ``N`` gyroscope vectors (``deg/s``), then ``N``
    magnetometer vectors (``uT``). Each sample therefore occupies ``36`` bytes.
    """
    if isinstance(sample_rate_hz, bool) or sample_rate_hz not in MOVESENSE_IMU9_RATES_HZ:
        raise MovesenseProtocolError(f"unsupported Movesense IMU9 sample rate {sample_rate_hz} Hz")
    raw = bytes(payload)
    if len(raw) < 40 or (len(raw) - 4) % 36 != 0:
        raise MovesenseProtocolError(
            "Movesense IMU9 payload requires a 4-byte timestamp and >= 1 36-byte 9-axis block"
        )
    (timestamp_ms,) = struct.unpack_from("<I", raw, 0)
    sample_count = (len(raw) - 4) // 36
    floats = struct.unpack_from(f"<{sample_count * 9}f", raw, 4)
    checked = tuple(_require_finite_float(v, "IMU9 sample") for v in floats)
    vec_stride = sample_count * 3
    acc_flat = checked[0:vec_stride]
    gyro_flat = checked[vec_stride : vec_stride * 2]
    mag_flat = checked[vec_stride * 2 : vec_stride * 3]
    acc = tuple((acc_flat[i], acc_flat[i + 1], acc_flat[i + 2]) for i in range(0, vec_stride, 3))
    gyro = tuple(
        (gyro_flat[i], gyro_flat[i + 1], gyro_flat[i + 2]) for i in range(0, vec_stride, 3)
    )
    mag = tuple((mag_flat[i], mag_flat[i + 1], mag_flat[i + 2]) for i in range(0, vec_stride, 3))
    return MovesenseImu9Batch(
        timestamp_ms=timestamp_ms,
        sample_rate_hz=sample_rate_hz,
        acc_m_s2=acc,
        gyro_deg_s=gyro,
        mag_ut=mag,
    )


def parse_movesense_temp_payload(
    payload: bytes | bytearray | memoryview,
) -> MovesenseTempSample:
    """Parse a Movesense ``/Meas/Temp`` payload (``uint32le`` ms + ``float32le`` K)."""
    raw = bytes(payload)
    if len(raw) != 8:
        raise MovesenseProtocolError("Movesense Temp payload requires exactly 8 bytes")
    timestamp_ms, kelvin = struct.unpack_from("<If", raw, 0)
    kelvin = _require_finite_float(kelvin, "temperature kelvin")
    if kelvin <= 0.0:
        raise MovesenseProtocolError(
            f"Movesense temperature must be strictly above 0 K, received {kelvin}"
        )
    return MovesenseTempSample(
        timestamp_ms=timestamp_ms,
        kelvin=kelvin,
        celsius=kelvin - MOVESENSE_KELVIN_OFFSET,
    )


__all__ = [
    "MOVESENSE_CMD_HELLO",
    "MOVESENSE_CMD_SUBSCRIBE",
    "MOVESENSE_CMD_UNSUBSCRIBE",
    "MOVESENSE_ECG_RATES_HZ",
    "MOVESENSE_ECG_RAW_UV_PER_LSB",
    "MOVESENSE_GSP_NOTIFY_UUID",
    "MOVESENSE_GSP_SERVICE_UUID",
    "MOVESENSE_GSP_WRITE_UUID",
    "MOVESENSE_IMU9_RATES_HZ",
    "MOVESENSE_KELVIN_OFFSET",
    "MOVESENSE_RESP_COMMAND_RESPONSE",
    "MOVESENSE_RESP_DATA",
    "MOVESENSE_RESP_DATA_PART2",
    "MovesenseCommandResponse",
    "MovesenseEcgBatch",
    "MovesenseGspPacket",
    "MovesenseGspReassembler",
    "MovesenseHrSample",
    "MovesenseImu9Batch",
    "MovesenseProtocolError",
    "MovesenseTempSample",
    "build_movesense_hello_command",
    "build_movesense_subscribe_command",
    "build_movesense_unsubscribe_command",
    "parse_movesense_command_response",
    "parse_movesense_ecg_payload",
    "parse_movesense_hr_payload",
    "parse_movesense_imu9_payload",
    "parse_movesense_temp_payload",
]
