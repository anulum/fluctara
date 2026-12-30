# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Movesense GSP codec and frame-builder unit tests
"""Unit tests for the Movesense HR2 / Flash GSP codec and canonical SignalFrame builders."""

from __future__ import annotations

import math
import struct

import pytest

from fluctara.contracts.frames import (
    FRAME_SCHEMA_V1,
    PrivacyClass,
    QualityAnnotation,
    QualitySeverity,
    TimeOrigin,
    TimeRole,
)
from fluctara.devices.catalog import (
    DEVICE_CATALOG,
    DeviceTransport,
    DeviceType,
    IntegrationStatus,
)
from fluctara.devices.sensor_projector import (
    ChannelProjectionConfig,
    ReferenceSensorProjector,
)
from fluctara.devices.wearables.movesense_frames import (
    MOVESENSE_DEFAULT_UNCERTAINTY_NS,
    MOVESENSE_SOURCE_KIND,
    _build_time_point,
    movesense_ecg_to_signal_frame,
    movesense_hr_to_signal_frame,
    movesense_imu9_to_signal_frame,
    movesense_temp_to_signal_frame,
)
from fluctara.devices.wearables.movesense_gsp import (
    MOVESENSE_CMD_HELLO,
    MOVESENSE_CMD_SUBSCRIBE,
    MOVESENSE_CMD_UNSUBSCRIBE,
    MOVESENSE_ECG_RAW_UV_PER_LSB,
    MOVESENSE_GSP_NOTIFY_UUID,
    MOVESENSE_GSP_SERVICE_UUID,
    MOVESENSE_GSP_WRITE_UUID,
    MOVESENSE_KELVIN_OFFSET,
    MOVESENSE_RESP_COMMAND_RESPONSE,
    MOVESENSE_RESP_DATA,
    MOVESENSE_RESP_DATA_PART2,
    MovesenseGspReassembler,
    MovesenseProtocolError,
    build_movesense_hello_command,
    build_movesense_subscribe_command,
    build_movesense_unsubscribe_command,
    parse_movesense_command_response,
    parse_movesense_ecg_payload,
    parse_movesense_hr_payload,
    parse_movesense_imu9_payload,
    parse_movesense_temp_payload,
)


def test_movesense_gsp_constants_and_commands() -> None:
    """Verify official Movesense GSP UUIDs and binary client command builders."""
    assert MOVESENSE_GSP_SERVICE_UUID == "34802252-7185-4d5d-b431-630e7050e8f0"
    assert MOVESENSE_GSP_WRITE_UUID == "34800001-7185-4d5d-b431-630e7050e8f0"
    assert MOVESENSE_GSP_NOTIFY_UUID == "34800002-7185-4d5d-b431-630e7050e8f0"
    assert math.isclose(MOVESENSE_ECG_RAW_UV_PER_LSB, 0.3814697265625, rel_tol=0.0, abs_tol=1e-15)

    assert build_movesense_hello_command() == bytes([MOVESENSE_CMD_HELLO, 1])
    assert build_movesense_hello_command(42) == bytes([MOVESENSE_CMD_HELLO, 42])
    assert build_movesense_subscribe_command(10, "/Meas/ECG/250") == (
        bytes([MOVESENSE_CMD_SUBSCRIBE, 10]) + b"/Meas/ECG/250"
    )
    assert build_movesense_subscribe_command(11, "  Meas/HR  ") == (
        bytes([MOVESENSE_CMD_SUBSCRIBE, 11]) + b"Meas/HR"
    )
    assert build_movesense_unsubscribe_command(10) == bytes([MOVESENSE_CMD_UNSUBSCRIBE, 10])

    for bad_ref in (0, 256, -1, True):
        with pytest.raises(MovesenseProtocolError, match="client_ref"):
            build_movesense_hello_command(bad_ref)

    for bad_path in ("", "   ", "Invalid/Path", "/Meas/ECG\x00", "/Meas/ECG/µ", "/" + "a" * 128):
        with pytest.raises(MovesenseProtocolError, match="resource path"):
            build_movesense_subscribe_command(1, bad_path)


def test_command_response_and_reassembler_multi_fragment_and_refusals() -> None:
    """Verify command acks, multi-packet DATA + DATA_PART2 reassembly, and fail-closed refusals."""
    ack_ok = parse_movesense_command_response(bytes([MOVESENSE_RESP_COMMAND_RESPONSE, 7, 0, 0xAA]))
    assert ack_ok.client_ref == 7
    assert ack_ok.status_code == 0
    assert ack_ok.ok is True
    assert ack_ok.extra == b"\xaa"

    ack_err = parse_movesense_command_response(bytes([MOVESENSE_RESP_COMMAND_RESPONSE, 7, 4]))
    assert ack_err.ok is False
    assert ack_err.status_code == 4
    assert ack_err.extra == b""

    with pytest.raises(MovesenseProtocolError, match="at least 3 bytes"):
        parse_movesense_command_response(bytes([0x01, 7]))
    with pytest.raises(MovesenseProtocolError, match="expected COMMAND_RESPONSE"):
        parse_movesense_command_response(bytes([0x02, 7, 0]))

    with pytest.raises(MovesenseProtocolError, match="max_reassembled_bytes"):
        MovesenseGspReassembler(max_reassembled_bytes=4)
    with pytest.raises(MovesenseProtocolError, match="max_reassembled_bytes"):
        MovesenseGspReassembler(max_reassembled_bytes=True)

    reassembler = MovesenseGspReassembler(max_reassembled_bytes=64)
    reassembler.register_expected_bytes(10, 40)
    with pytest.raises(MovesenseProtocolError, match="expected_bytes"):
        reassembler.register_expected_bytes(10, 0)
    with pytest.raises(MovesenseProtocolError, match="expected_bytes"):
        reassembler.register_expected_bytes(10, 65)
    with pytest.raises(MovesenseProtocolError, match="expected_bytes"):
        reassembler.register_expected_bytes(10, True)

    # 40-byte payload split across DATA (18 B) + DATA_PART2 (18 B) + DATA_PART2 (4 B).
    full_payload = bytes(range(40))
    assert reassembler.feed(bytes([MOVESENSE_RESP_DATA, 10]) + full_payload[:18]) is None
    assert reassembler.feed(bytes([MOVESENSE_RESP_DATA_PART2, 10]) + full_payload[18:36]) is None
    done = reassembler.feed(bytes([MOVESENSE_RESP_DATA_PART2, 10]) + full_payload[36:])
    assert done is not None
    assert done.packet_type == MOVESENSE_RESP_DATA
    assert done.client_ref == 10
    assert done.payload == full_payload

    # Orphan DATA_PART2 without a buffered DATA head must fail closed.
    with pytest.raises(MovesenseProtocolError, match="orphan DATA_PART2"):
        reassembler.feed(bytes([MOVESENSE_RESP_DATA_PART2, 10, 1, 2, 3]))

    # Immediate complete DATA (and per-call expected_payload_len override) works cleanly.
    immediate = reassembler.feed(bytes([MOVESENSE_RESP_DATA, 11, 1, 2, 3, 4]))
    assert immediate is not None and immediate.payload == b"\x01\x02\x03\x04"

    # Buffer then clear one ref, and buffer then clear all refs.
    assert reassembler.feed(bytes([MOVESENSE_RESP_DATA, 12, 1, 2]), expected_payload_len=6) is None
    reassembler.clear(12)
    with pytest.raises(MovesenseProtocolError, match="orphan DATA_PART2"):
        reassembler.feed(bytes([MOVESENSE_RESP_DATA_PART2, 12, 3, 4]))

    assert reassembler.feed(bytes([MOVESENSE_RESP_DATA, 12, 1, 2]), expected_payload_len=6) is None
    reassembler.clear()
    with pytest.raises(MovesenseProtocolError, match="orphan DATA_PART2"):
        reassembler.feed(bytes([MOVESENSE_RESP_DATA_PART2, 12, 3, 4]))

    # COMMAND_RESPONSE clears any stale partial buffer for that client_ref.
    assert reassembler.feed(bytes([MOVESENSE_RESP_DATA, 10]) + full_payload[:10]) is None
    ack_pkt = reassembler.feed(bytes([MOVESENSE_RESP_COMMAND_RESPONSE, 10, 0]))
    assert ack_pkt is not None and ack_pkt.packet_type == MOVESENSE_RESP_COMMAND_RESPONSE
    with pytest.raises(MovesenseProtocolError, match="orphan DATA_PART2"):
        reassembler.feed(bytes([MOVESENSE_RESP_DATA_PART2, 10, 1, 2]))

    # Continuation overflow fails closed and drops buffer.
    assert (
        reassembler.feed(bytes([MOVESENSE_RESP_DATA, 13]) + b"a" * 40, expected_payload_len=60)
        is None
    )
    with pytest.raises(MovesenseProtocolError, match="exceeds max"):
        reassembler.feed(bytes([MOVESENSE_RESP_DATA_PART2, 13]) + b"b" * 30)

    # Error paths on header, empty body, invalid override, oversized single DATA, unknown type.
    with pytest.raises(MovesenseProtocolError, match="at least 2 header bytes"):
        reassembler.feed(b"\x02")
    with pytest.raises(MovesenseProtocolError, match="must not be empty"):
        reassembler.feed(bytes([MOVESENSE_RESP_DATA, 10]))
    with pytest.raises(MovesenseProtocolError, match="expected_payload_len"):
        reassembler.feed(bytes([MOVESENSE_RESP_DATA, 10, 1]), expected_payload_len=0)
    with pytest.raises(MovesenseProtocolError, match="expected_payload_len"):
        reassembler.feed(bytes([MOVESENSE_RESP_DATA, 10, 1]), expected_payload_len=True)
    with pytest.raises(MovesenseProtocolError, match="exceeds max"):
        reassembler.feed(bytes([MOVESENSE_RESP_DATA, 11]) + b"x" * 65)
    with pytest.raises(MovesenseProtocolError, match="unsupported Movesense GSP packet type"):
        reassembler.feed(bytes([0xFF, 10, 1]))


def test_parse_movesense_ecg_golden_vectors_and_refusals() -> None:
    """Verify raw MAX30003 ADC scaling (0.3814697265625 uV/LSB) and /mV float32 parsing."""
    # Golden vector shared identically with fluctara-app movesense-ble.test.ts:
    # timestamp = 123456 ms, raw ticks = [0, 2621, -1311]
    raw_ecg_payload = struct.pack("<I3i", 123_456, 0, 2621, -1311)
    batch = parse_movesense_ecg_payload(raw_ecg_payload, sample_rate_hz=250)
    assert batch.timestamp_ms == 123_456
    assert batch.sample_rate_hz == 250
    assert batch.source_millivolts is False
    assert batch.samples_uv == (
        0.0,
        2621 * MOVESENSE_ECG_RAW_UV_PER_LSB,
        -1311 * MOVESENSE_ECG_RAW_UV_PER_LSB,
    )
    assert math.isclose(batch.samples_uv[1], 999.8321533203125, rel_tol=0.0, abs_tol=1e-12)

    mv_payload = struct.pack("<I2f", 5000, 1.25, -0.5)
    mv_batch = parse_movesense_ecg_payload(mv_payload, sample_rate_hz=500, millivolts=True)
    assert mv_batch.source_millivolts is True
    assert mv_batch.samples_uv == (1250.0, -500.0)

    with pytest.raises(MovesenseProtocolError, match="unsupported Movesense ECG sample rate"):
        parse_movesense_ecg_payload(raw_ecg_payload, sample_rate_hz=130)
    with pytest.raises(MovesenseProtocolError, match="unsupported Movesense ECG sample rate"):
        parse_movesense_ecg_payload(raw_ecg_payload, sample_rate_hz=True)
    with pytest.raises(MovesenseProtocolError, match="4-byte timestamp"):
        parse_movesense_ecg_payload(b"\x00\x00\x00\x00")
    with pytest.raises(MovesenseProtocolError, match="4-byte timestamp"):
        parse_movesense_ecg_payload(raw_ecg_payload + b"\x00")
    with pytest.raises(MovesenseProtocolError, match="non-finite"):
        parse_movesense_ecg_payload(struct.pack("<If", 10, float("nan")), millivolts=True)
    with pytest.raises(MovesenseProtocolError, match="non-finite"):
        parse_movesense_ecg_payload(struct.pack("<If", 10, float("inf")), millivolts=True)


def test_parse_movesense_hr_imu9_temp_golden_vectors_and_refusals() -> None:
    """Verify /Meas/HR, multi-sample Whiteboard /Meas/IMU9, and /Meas/Temp parsers."""
    # Golden HR payload: 64.5 BPM + RR [930, 922] ms
    hr_payload = struct.pack("<f2H", 64.5, 930, 922)
    hr = parse_movesense_hr_payload(hr_payload)
    assert math.isclose(hr.average_bpm, 64.5, rel_tol=0.0, abs_tol=1e-6)
    assert hr.rr_ms == (930, 922)

    hr_no_rr = parse_movesense_hr_payload(struct.pack("<f", 72.0))
    assert hr_no_rr.average_bpm == 72.0
    assert hr_no_rr.rr_ms == ()

    with pytest.raises(MovesenseProtocolError, match="4-byte float32"):
        parse_movesense_hr_payload(b"\x00\x00")
    with pytest.raises(MovesenseProtocolError, match="4-byte float32"):
        parse_movesense_hr_payload(struct.pack("<fB", 60.0, 1))
    with pytest.raises(MovesenseProtocolError, match="non-finite"):
        parse_movesense_hr_payload(struct.pack("<f", float("nan")))
    with pytest.raises(MovesenseProtocolError, match="out of valid range"):
        parse_movesense_hr_payload(struct.pack("<f", 0.0))
    with pytest.raises(MovesenseProtocolError, match="out of valid range"):
        parse_movesense_hr_payload(struct.pack("<f", 301.0))
    with pytest.raises(MovesenseProtocolError, match="strictly positive"):
        parse_movesense_hr_payload(struct.pack("<fH", 60.0, 0))

    # Golden IMU9 multi-sample (N=2) Whiteboard array layout:
    # timestamp=9000, arrayAcc[2], arrayGyro[2], arrayMagn[2]
    imu9_payload = struct.pack(
        "<I18f",
        9000,
        0.5,
        -0.25,
        9.81,
        0.75,
        -0.5,
        9.75,  # arrayAcc (m/s2)
        1.0,
        -2.0,
        3.5,
        1.5,
        -2.5,
        4.0,  # arrayGyro (deg/s)
        20.0,
        -15.0,
        42.5,
        21.0,
        -14.5,
        43.0,  # arrayMagn (uT)
    )
    imu = parse_movesense_imu9_payload(imu9_payload, sample_rate_hz=52)
    assert imu.timestamp_ms == 9000
    assert imu.sample_rate_hz == 52
    assert len(imu.acc_m_s2) == 2
    assert math.isclose(imu.acc_m_s2[0][2], 9.81, abs_tol=1e-5)
    assert imu.gyro_deg_s[1] == (1.5, -2.5, 4.0)
    assert imu.mag_ut[0] == (20.0, -15.0, 42.5)

    with pytest.raises(MovesenseProtocolError, match="unsupported Movesense IMU9 sample rate"):
        parse_movesense_imu9_payload(imu9_payload, sample_rate_hz=100)
    with pytest.raises(MovesenseProtocolError, match="unsupported Movesense IMU9 sample rate"):
        parse_movesense_imu9_payload(imu9_payload, sample_rate_hz=True)
    with pytest.raises(MovesenseProtocolError, match="36-byte"):
        parse_movesense_imu9_payload(b"\x00" * 39)
    with pytest.raises(MovesenseProtocolError, match="36-byte"):
        parse_movesense_imu9_payload(b"\x00" * 44)
    bad_imu = struct.pack("<I9f", 10, 0.0, 0.0, float("nan"), 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    with pytest.raises(MovesenseProtocolError, match="non-finite"):
        parse_movesense_imu9_payload(bad_imu, sample_rate_hz=52)

    # Golden Temp payload: timestamp=42000, 309.65 K -> 36.5 Cel
    temp_payload = struct.pack("<If", 42_000, 309.65)
    temp = parse_movesense_temp_payload(temp_payload)
    assert temp.timestamp_ms == 42_000
    assert math.isclose(temp.kelvin, 309.65, abs_tol=1e-4)
    assert math.isclose(temp.celsius, 309.65 - MOVESENSE_KELVIN_OFFSET, abs_tol=1e-4)

    with pytest.raises(MovesenseProtocolError, match="exactly 8 bytes"):
        parse_movesense_temp_payload(b"\x00" * 4)
    with pytest.raises(MovesenseProtocolError, match="non-finite"):
        parse_movesense_temp_payload(struct.pack("<If", 1, float("inf")))
    with pytest.raises(MovesenseProtocolError, match="strictly above 0 K"):
        parse_movesense_temp_payload(struct.pack("<If", 1, 0.0))


def test_signal_frames_and_reference_sensor_projector_routing() -> None:
    """Verify canonical SignalFrames and real ReferenceSensorProjector mode auto-selection."""
    ecg_batch = parse_movesense_ecg_payload(
        struct.pack("<I4i", 1000, 0, 1000, -1000, 500),
        sample_rate_hz=250,
    )
    quality_note = [
        QualityAnnotation(
            code="movesense.gsp_ok",
            severity=QualitySeverity.INFORMATION,
            channel_index=0,
        )
    ]
    ecg_frame_device = movesense_ecg_to_signal_frame(
        ecg_batch,
        stream_id="ble.movesense.ecg",
        source_id="movesense-203130",
        epoch_id="ep-ms-1",
        sequence=1,
        quality=quality_note,
    )
    assert ecg_frame_device.schema_id == FRAME_SCHEMA_V1
    assert ecg_frame_device.privacy_class is PrivacyClass.HEALTH
    assert ecg_frame_device.source.source_kind == MOVESENSE_SOURCE_KIND
    assert ecg_frame_device.time.role is TimeRole.SOURCE_DEVICE
    assert ecg_frame_device.time.origin is TimeOrigin.DEVICE_MEASURED
    assert ecg_frame_device.time.ticks == 1_000_000_000
    assert ecg_frame_device.time.uncertainty_ns == MOVESENSE_DEFAULT_UNCERTAINTY_NS
    assert ecg_frame_device.channels[0].measure_id == "cardiac.ecg"
    assert ecg_frame_device.channels[0].unit_ucum == "uV"

    hr_rr_frame = movesense_hr_to_signal_frame(
        parse_movesense_hr_payload(struct.pack("<f2H", 64.5, 930, 922)),
        stream_id="ble.movesense.hr",
        source_id="movesense-203130",
        epoch_id="ep-ms-1",
        sequence=2,
        host_ticks_ns=2_000_000_000,
    )
    assert hr_rr_frame.time.role is TimeRole.HOST_RECEIVE
    assert hr_rr_frame.time.origin is TimeOrigin.HOST_OBSERVED
    assert hr_rr_frame.channels[0].measure_id == "cardiac.rr"
    assert hr_rr_frame.channels[0].unit_ucum == "ms"
    assert hr_rr_frame.samples.values == [930.0, 922.0]

    hr_bpm_frame = movesense_hr_to_signal_frame(
        parse_movesense_hr_payload(struct.pack("<f", 72.0)),
        stream_id="ble.movesense.hr",
        source_id="movesense-203130",
        epoch_id="ep-ms-1",
        sequence=3,
        host_ticks_ns=3_000_000_000,
        model="Movesense Flash",
        quality=quality_note,
    )
    assert hr_bpm_frame.channels[0].measure_id == "cardiac.hr"
    assert hr_bpm_frame.channels[0].unit_ucum == "{beats}/min"
    assert hr_bpm_frame.source.model == "Movesense Flash"

    imu_batch = parse_movesense_imu9_payload(
        struct.pack(
            "<I18f",
            2000,
            0.1,
            0.2,
            9.8,
            0.3,
            0.4,
            9.7,
            1.0,
            2.0,
            3.0,
            4.0,
            5.0,
            6.0,
            10.0,
            20.0,
            30.0,
            40.0,
            50.0,
            60.0,
        ),
        sample_rate_hz=52,
    )
    imu_frame = movesense_imu9_to_signal_frame(
        imu_batch,
        stream_id="ble.movesense.imu9",
        source_id="movesense-203130",
        epoch_id="ep-ms-1",
        sequence=4,
        host_ticks_ns=4_000_000_000,
    )
    assert len(imu_frame.channels) == 9
    assert [c.unit_ucum for c in imu_frame.channels] == [
        "m/s2",
        "m/s2",
        "m/s2",
        "deg/s",
        "deg/s",
        "deg/s",
        "uT",
        "uT",
        "uT",
    ]
    assert imu_frame.sample_count == 2
    assert len(imu_frame.samples.values) == 18

    temp_frame = movesense_temp_to_signal_frame(
        parse_movesense_temp_payload(struct.pack("<If", 5000, 309.65)),
        stream_id="ble.movesense.temp",
        source_id="movesense-203130",
        epoch_id="ep-ms-1",
        sequence=5,
        host_ticks_ns=5_000_000_000,
    )
    assert temp_frame.channels[0].measure_id == "thermal.skin_temp"
    assert temp_frame.channels[0].unit_ucum == "Cel"
    assert math.isclose(float(temp_frame.samples.values[0]), 36.5, abs_tol=1e-4)

    # Real ReferenceSensorProjector ingestion checks.
    projector = ReferenceSensorProjector()
    projector.configure_channel("ble.movesense.hr", 0, ChannelProjectionConfig(mode="auto"))
    projector.configure_channel("ble.movesense.ecg", 0, ChannelProjectionConfig(mode="auto"))
    projector.configure_channel("ble.movesense.temp", 0, ChannelProjectionConfig(mode="auto"))
    hr_proj = projector.ingest_frame(hr_rr_frame)
    ecg_proj = projector.ingest_frame(ecg_frame_device)
    temp_proj = projector.ingest_frame(temp_frame)
    assert hr_proj["channels"][0]["resolved_mode"] == "interval_beat_to_phase"
    assert ecg_proj["channels"][0]["resolved_mode"] == "causal_quadrature_pll"
    assert temp_proj["channels"][0]["resolved_mode"] == "causal_quadrature_pll"

    # TimePoint guard checks.
    with pytest.raises(MovesenseProtocolError, match="non-negative integer"):
        _build_time_point(
            source_id="s",
            epoch_id="e",
            sequence=-1,
            host_ticks_ns=0,
            device_timestamp_ms=None,
            uncertainty_ns=100,
        )
    with pytest.raises(MovesenseProtocolError, match="non-negative integer"):
        _build_time_point(
            source_id="s",
            epoch_id="e",
            sequence=True,
            host_ticks_ns=0,
            device_timestamp_ms=None,
            uncertainty_ns=100,
        )
    with pytest.raises(MovesenseProtocolError, match="either host_ticks_ns or device_timestamp_ms"):
        _build_time_point(
            source_id="s",
            epoch_id="e",
            sequence=1,
            host_ticks_ns=None,
            device_timestamp_ms=None,
            uncertainty_ns=100,
        )


def test_movesense_catalog_entries_honest_status() -> None:
    """A codec can decode a frame without giving either model a browser connection."""
    for dt in (DeviceType.MOVESENSE_HR2, DeviceType.MOVESENSE_FLASH):
        info = DEVICE_CATALOG[dt]
        assert info.sample_rate == 250
        assert info.board_id == -1
        assert info.server_connectable is False
        assert info.integration is IntegrationStatus.NOT_INTEGRATED
        assert info.paths[0].status is IntegrationStatus.NOT_INTEGRATED
        assert "decoder" in info.paths[0].requirement
        assert "GSP browser pairing is unavailable" in info.paths[0].requirement
        assert [p.transport for p in info.paths] == [DeviceTransport.WEB_BLUETOOTH]
    assert "movesense md" in DEVICE_CATALOG[DeviceType.MOVESENSE_FLASH].paths[0].requirement.lower()
