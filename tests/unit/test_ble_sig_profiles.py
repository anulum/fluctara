# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bluetooth SIG GATT profile codecs and frame-builder unit tests
"""Unit tests for Bluetooth SIG 0x1822 PLX, 0x1809 HTS, 0x180F BAS, and 0x180A DIS."""

from __future__ import annotations

import hashlib
import math
import struct
from collections.abc import Callable

import numpy as np
import pytest

from fluctara.contracts.frames import FRAME_SCHEMA_V1, PrivacyClass, QualitySeverity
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
from fluctara.devices.thermal import (
    decode_ieee11073_float32,
    decode_ieee11073_sfloat16,
    parse_cosinuss_temperature_2a1c,
)
from fluctara.devices.wearables.ble_sig_frames import (
    BLE_BATTERY_SOURCE_KIND,
    BLE_PLX_SOURCE_KIND,
    BLE_SIG_DEFAULT_UNCERTAINTY_NS,
    BLE_THERMOMETER_SOURCE_KIND,
    ble_battery_to_signal_frame,
    ble_plx_to_signal_frame,
    ble_temperature_to_signal_frame,
)
from fluctara.devices.wearables.ble_sig_profiles import (
    BLE_BATTERY_LEVEL_UUID,
    BLE_BATTERY_SERVICE_UUID,
    BLE_DEVICE_INFO_SERVICE_UUID,
    BLE_DIS_FIRMWARE_REVISION_UUID,
    BLE_DIS_HARDWARE_REVISION_UUID,
    BLE_DIS_MANUFACTURER_NAME_UUID,
    BLE_DIS_MODEL_NUMBER_UUID,
    BLE_DIS_SERIAL_NUMBER_UUID,
    BLE_DIS_SOFTWARE_REVISION_UUID,
    BLE_HEALTH_THERMOMETER_SERVICE_UUID,
    BLE_INTERMEDIATE_TEMPERATURE_UUID,
    BLE_PLX_CONTINUOUS_UUID,
    BLE_PLX_SERVICE_UUID,
    BLE_PLX_SPOT_CHECK_UUID,
    BLE_TEMPERATURE_MEASUREMENT_UUID,
    BleGattDateTime,
    BleSigProfileError,
    decode_ieee11073_float,
    decode_ieee11073_sfloat,
    hash_ble_serial_number,
    parse_ble_battery_level,
    parse_ble_device_information,
    parse_ble_dis_text,
    parse_ble_plx_continuous,
    parse_ble_plx_spot_check,
    parse_ble_temperature_measurement,
)


def _encode_sfloat(mantissa: int, exponent: int) -> int:
    return ((exponent & 0x0F) << 12) | (mantissa & 0x0FFF)


def _encode_float(mantissa: int, exponent: int) -> int:
    return ((exponent & 0xFF) << 24) | (mantissa & 0x00FFFFFF)


def test_ieee11073_sfloat_and_float_golden_vectors_and_sentinels() -> None:
    """Verify IEEE-11073 SFLOAT/FLOAT decoding and fail-closed rejection of all 5 sentinels."""
    assert BLE_PLX_SERVICE_UUID == 0x1822
    assert BLE_PLX_SPOT_CHECK_UUID == 0x2A5E
    assert BLE_PLX_CONTINUOUS_UUID == 0x2A5F
    assert BLE_HEALTH_THERMOMETER_SERVICE_UUID == 0x1809
    assert BLE_TEMPERATURE_MEASUREMENT_UUID == 0x2A1C
    assert BLE_INTERMEDIATE_TEMPERATURE_UUID == 0x2A1E
    assert BLE_BATTERY_SERVICE_UUID == 0x180F
    assert BLE_BATTERY_LEVEL_UUID == 0x2A19
    assert BLE_DEVICE_INFO_SERVICE_UUID == 0x180A
    assert BLE_DIS_MODEL_NUMBER_UUID == 0x2A24
    assert BLE_DIS_SERIAL_NUMBER_UUID == 0x2A25
    assert BLE_DIS_FIRMWARE_REVISION_UUID == 0x2A26
    assert BLE_DIS_HARDWARE_REVISION_UUID == 0x2A27
    assert BLE_DIS_SOFTWARE_REVISION_UUID == 0x2A28
    assert BLE_DIS_MANUFACTURER_NAME_UUID == 0x2A29

    # SFLOAT golden vectors (shared with fluctara-app ble-sig-profiles.test.ts):
    # 98.5 -> mantissa 985, exp -1 -> 0xF3D9; -12.5 -> mantissa -125, exp -1
    assert math.isclose(decode_ieee11073_sfloat(_encode_sfloat(985, -1)), 98.5, abs_tol=1e-9)
    assert math.isclose(decode_ieee11073_sfloat(_encode_sfloat(72, 0)), 72.0, abs_tol=1e-9)
    assert math.isclose(decode_ieee11073_sfloat(_encode_sfloat(-125, -1)), -12.5, abs_tol=1e-9)
    assert math.isclose(decode_ieee11073_sfloat(_encode_sfloat(35, 1)), 350.0, abs_tol=1e-9)

    for sentinel in (0x07FE, 0x07FF, 0x0800, 0x0801, 0x0802):
        with pytest.raises(BleSigProfileError, match="reserved sentinel"):
            decode_ieee11073_sfloat(sentinel)
    for bad_sfloat in (-1, 0x10000, True):
        with pytest.raises(BleSigProfileError, match="uint16"):
            decode_ieee11073_sfloat(bad_sfloat)

    # FLOAT golden vectors: 36.75 -> mantissa 3675, exp -2; -5.5 -> mantissa -55, exp -1
    assert math.isclose(decode_ieee11073_float(_encode_float(3675, -2)), 36.75, abs_tol=1e-9)
    assert math.isclose(decode_ieee11073_float(_encode_float(986, -1)), 98.6, abs_tol=1e-9)
    assert math.isclose(decode_ieee11073_float(_encode_float(-55, -1)), -5.5, abs_tol=1e-9)
    assert math.isclose(decode_ieee11073_float(_encode_float(2, 2)), 200.0, abs_tol=1e-9)

    for sentinel in (0x007FFFFE, 0x007FFFFF, 0x00800000, 0x00800001, 0x00800002):
        with pytest.raises(BleSigProfileError, match="reserved sentinel"):
            decode_ieee11073_float(sentinel)
    for bad_float in (-1, 0x100000000, True):
        with pytest.raises(BleSigProfileError, match="uint32"):
            decode_ieee11073_float(bad_float)

    # Non-zero exponent with mantissa matching sentinel bits is valid per IEEE-11073.
    assert math.isclose(
        decode_ieee11073_float(_encode_float(0x007FFFFE, -6)),
        8.388606,
        abs_tol=1e-6,
    )


def test_unsigned_sensor_words_keep_both_signs() -> None:
    """Decode integer scalars from little-endian arrays as the same bits as a packet."""
    short = np.frombuffer(bytes.fromhex("f60f fff7"), dtype="<u2")
    long = np.frombuffer(bytes.fromhex("f6ffff00 6d0100ff"), dtype="<u4")
    for decode_short in (decode_ieee11073_sfloat, decode_ieee11073_sfloat16):
        assert decode_short(short[0]) == -10.0
        assert decode_short(short[1]) == pytest.approx(204.7)
    for decode_long in (decode_ieee11073_float, decode_ieee11073_float32):
        assert decode_long(long[0]) == -10.0
        assert decode_long(long[1]) == 36.5

    payload = b"\x00" + long[1:].tobytes()
    assert parse_ble_temperature_measurement(payload).celsius == 36.5
    assert parse_cosinuss_temperature_2a1c(payload).temperature_c == 36.5


@pytest.mark.parametrize(
    ("decode", "error"),
    [
        (decode_ieee11073_sfloat, BleSigProfileError),
        (decode_ieee11073_float, BleSigProfileError),
        (decode_ieee11073_sfloat16, ValueError),
        (decode_ieee11073_float32, ValueError),
    ],
)
def test_decimal_word_requires_an_integer(
    decode: Callable[..., float], error: type[ValueError]
) -> None:
    """Reject non-integers, booleans and values outside either word size."""
    for invalid in (False, True, np.bool_(True), 1.0, 1.5, None, b"1", "1", -1, 1 << 32):
        with pytest.raises(error, match="requires"):
            decode(invalid)


def test_every_sfloat_word_in_both_profiles() -> None:
    """Check every 16-bit pattern against a signed decimal literal."""
    for raw in range(1 << 16):
        if 0x07FE <= raw <= 0x0802:
            with pytest.raises(BleSigProfileError, match="reserved sentinel"):
                decode_ieee11073_sfloat(raw)
            with pytest.raises(ValueError, match=f"reserved sentinel 0x{raw:04x}"):
                decode_ieee11073_sfloat16(raw)
            continue
        high, low = divmod(raw, 4096)
        exponent = high if high < 8 else high - 16
        mantissa = low if low < 2048 else low - 4096
        expected = float(f"{mantissa}e{exponent}")
        actual = decode_ieee11073_sfloat(raw)
        assert abs(actual - expected) <= math.ulp(expected), hex(raw)
        assert decode_ieee11073_sfloat16(raw) == actual


def test_float_extremes_at_every_decimal_exponent() -> None:
    """Check signed extremes, zero and the five special patterns at every exponent."""
    edge = 1 << 23
    mantissas = (-edge, -edge + 1, -edge + 2, -edge + 3, -1, 0, 1, edge - 3, edge - 2, edge - 1)
    for exponent in range(-128, 128):
        for mantissa in mantissas:
            raw = _encode_float(mantissa, exponent)
            if 0x007FFFFE <= raw <= 0x00800002:
                with pytest.raises(BleSigProfileError, match="reserved sentinel"):
                    decode_ieee11073_float(raw)
                with pytest.raises(ValueError, match=f"reserved sentinel 0x{raw:08x}"):
                    decode_ieee11073_float32(raw)
                continue
            expected = float(f"{mantissa}e{exponent}")
            actual = decode_ieee11073_float(raw)
            assert math.isfinite(actual)
            assert abs(actual - expected) <= math.ulp(expected), hex(raw)
            assert decode_ieee11073_float32(raw) == actual

    for raw in (0x7F800000, 0x7F7FFFFF):
        payload = b"\x00" + raw.to_bytes(4, "little")
        with pytest.raises(BleSigProfileError, match="physical range"):
            parse_ble_temperature_measurement(payload)
        with pytest.raises(ValueError, match="temperature lies outside"):
            parse_cosinuss_temperature_2a1c(payload)


def test_parse_plx_continuous_and_spot_check_full_and_refusals() -> None:
    """Verify PLX 0x2A5F continuous and 0x2A5E spot-check parsing across all optional flags."""
    # Minimal 0x2A5F: flags=0, SpO2=98.5 %, PR=68 bpm
    minimal = struct.pack("<BHH", 0x00, _encode_sfloat(985, -1), _encode_sfloat(68, 0))
    m_min = parse_ble_plx_continuous(minimal)
    assert m_min.kind == "continuous"
    assert math.isclose(m_min.spo2_pct, 98.5, abs_tol=1e-9)
    assert math.isclose(m_min.pulse_rate_bpm, 68.0, abs_tol=1e-9)
    assert m_min.pulse_amplitude_index_pct is None

    # Full 0x2A5F with all 5 optional fields: fast, slow, meas_status, sensor_status, PAI
    full = (
        struct.pack(
            "<BHHHHHH",
            0x1F,
            _encode_sfloat(980, -1),
            _encode_sfloat(72, 0),
            _encode_sfloat(982, -1),
            _encode_sfloat(73, 0),
            _encode_sfloat(979, -1),
            _encode_sfloat(71, 0),
        )
        + struct.pack("<H", 0x0020)
        + bytes([0x04, 0x01, 0x00])
        + struct.pack("<H", _encode_sfloat(45, -1))
    )
    m_full = parse_ble_plx_continuous(full)
    assert math.isclose(m_full.spo2_fast_pct or 0.0, 98.2, abs_tol=1e-9)
    assert math.isclose(m_full.spo2_slow_pct or 0.0, 97.9, abs_tol=1e-9)
    assert m_full.measurement_status == 0x0020
    assert m_full.device_and_sensor_status == 0x000104
    assert math.isclose(m_full.pulse_amplitude_index_pct or 0.0, 4.5, abs_tol=1e-9)

    # 0x2A5F refusals: too short, range bounds, truncated optional fields, invalid PAI, trailing
    with pytest.raises(BleSigProfileError, match="at least 5 bytes"):
        parse_ble_plx_continuous(b"\x00\x01\x02")
    with pytest.raises(BleSigProfileError, match="SpO2 out of range"):
        parse_ble_plx_continuous(
            struct.pack("<BHH", 0, _encode_sfloat(105, 0), _encode_sfloat(70, 0))
        )
    with pytest.raises(BleSigProfileError, match="pulse rate out of range"):
        parse_ble_plx_continuous(
            struct.pack("<BHH", 0, _encode_sfloat(98, 0), _encode_sfloat(350, 0))
        )
    with pytest.raises(BleSigProfileError, match="truncated SpO2 fast"):
        parse_ble_plx_continuous(
            struct.pack("<BHH", 0x01, _encode_sfloat(98, 0), _encode_sfloat(70, 0))
        )
    with pytest.raises(BleSigProfileError, match="truncated PLX measurement status"):
        parse_ble_plx_continuous(
            struct.pack("<BHH", 0x04, _encode_sfloat(98, 0), _encode_sfloat(70, 0))
        )
    with pytest.raises(BleSigProfileError, match="truncated PLX device and sensor status"):
        parse_ble_plx_continuous(
            struct.pack("<BHH", 0x08, _encode_sfloat(98, 0), _encode_sfloat(70, 0))
        )
    with pytest.raises(BleSigProfileError, match="pulse amplitude index out of"):
        parse_ble_plx_continuous(
            struct.pack(
                "<BHHH", 0x10, _encode_sfloat(98, 0), _encode_sfloat(70, 0), _encode_sfloat(150, 0)
            )
        )
    with pytest.raises(BleSigProfileError, match="unexpected trailing bytes"):
        parse_ble_plx_continuous(minimal + b"\x00")

    # 0x2A5E Spot-Check minimal & full (timestamp, meas_status, sensor_status, PAI, clock unset)
    spot_min = struct.pack("<BHH", 0x00, _encode_sfloat(99, 0), _encode_sfloat(62, 0))
    s_min = parse_ble_plx_spot_check(spot_min)
    assert s_min.kind == "spot_check"
    assert s_min.timestamp is None
    assert s_min.device_clock_not_set is False

    spot_full = (
        struct.pack("<BHH", 0x1F, _encode_sfloat(975, -1), _encode_sfloat(64, 0))
        + struct.pack("<HBBBBB", 2026, 12, 6, 3, 15, 45)
        + struct.pack("<H", 0x0010)
        + bytes([0x01, 0x00, 0x00])
        + struct.pack("<H", _encode_sfloat(32, -1))
    )
    s_full = parse_ble_plx_spot_check(spot_full)
    assert s_full.timestamp == BleGattDateTime(2026, 12, 6, 3, 15, 45)
    assert s_full.measurement_status == 0x0010
    assert s_full.device_and_sensor_status == 1
    assert math.isclose(s_full.pulse_amplitude_index_pct or 0.0, 3.2, abs_tol=1e-9)
    assert s_full.device_clock_not_set is True

    # 0x2A5E refusals
    with pytest.raises(BleSigProfileError, match="at least 5 bytes"):
        parse_ble_plx_spot_check(b"\x00")
    with pytest.raises(BleSigProfileError, match="truncated GATT Date Time"):
        parse_ble_plx_spot_check(
            struct.pack("<BHH", 0x01, _encode_sfloat(98, 0), _encode_sfloat(70, 0))
        )
    with pytest.raises(BleSigProfileError, match="year out of range"):
        parse_ble_plx_spot_check(
            struct.pack(
                "<BHHHBBBBB",
                0x01,
                _encode_sfloat(98, 0),
                _encode_sfloat(70, 0),
                1200,
                1,
                1,
                0,
                0,
                0,
            )
        )
    with pytest.raises(BleSigProfileError, match="month/day out of range"):
        parse_ble_plx_spot_check(
            struct.pack(
                "<BHHHBBBBB",
                0x01,
                _encode_sfloat(98, 0),
                _encode_sfloat(70, 0),
                2026,
                13,
                1,
                0,
                0,
                0,
            )
        )
    with pytest.raises(BleSigProfileError, match="time-of-day out of range"):
        parse_ble_plx_spot_check(
            struct.pack(
                "<BHHHBBBBB", 0x01, _encode_sfloat(98, 0), _encode_sfloat(70, 0), 0, 0, 0, 24, 0, 0
            )
        )
    with pytest.raises(BleSigProfileError, match="truncated PLX spot-check measurement status"):
        parse_ble_plx_spot_check(
            struct.pack("<BHH", 0x02, _encode_sfloat(98, 0), _encode_sfloat(70, 0))
        )
    with pytest.raises(
        BleSigProfileError, match="truncated PLX spot-check device and sensor status"
    ):
        parse_ble_plx_spot_check(
            struct.pack("<BHH", 0x04, _encode_sfloat(98, 0), _encode_sfloat(70, 0))
        )
    with pytest.raises(BleSigProfileError, match="pulse amplitude index out of"):
        parse_ble_plx_spot_check(
            struct.pack(
                "<BHHH", 0x08, _encode_sfloat(98, 0), _encode_sfloat(70, 0), _encode_sfloat(-1, 0)
            )
        )
    with pytest.raises(BleSigProfileError, match="unexpected trailing bytes"):
        parse_ble_plx_spot_check(spot_min + b"\x00")


def test_parse_temperature_battery_and_dis_with_refusals() -> None:
    """Verify Health Thermometer 0x2A1C, Battery 0x2A19, and DIS 0x180A parsers."""
    # Celsius with timestamp and temperature type (2 = body)
    t_cel = parse_ble_temperature_measurement(
        struct.pack("<BIHBBBBBB", 0x06, _encode_float(3675, -2), 2026, 12, 6, 4, 0, 0, 2)
    )
    assert math.isclose(t_cel.celsius, 36.75, abs_tol=1e-9)
    assert t_cel.source_unit == "Cel"
    assert t_cel.temperature_type == "body"
    assert t_cel.timestamp == BleGattDateTime(2026, 12, 6, 4, 0, 0)

    # Fahrenheit 98.6 F -> 37.0 Cel
    t_fahr = parse_ble_temperature_measurement(struct.pack("<BI", 0x01, _encode_float(986, -1)))
    assert math.isclose(t_fahr.celsius, 37.0, abs_tol=1e-6)
    assert t_fahr.source_unit == "[degF]"
    assert t_fahr.timestamp is None
    assert t_fahr.temperature_type is None

    with pytest.raises(BleSigProfileError, match="at least 5 bytes"):
        parse_ble_temperature_measurement(b"\x00\x01")
    with pytest.raises(BleSigProfileError, match="physical range"):
        parse_ble_temperature_measurement(struct.pack("<BI", 0x00, _encode_float(120, 0)))
    with pytest.raises(BleSigProfileError, match="truncated Health Thermometer temperature type"):
        parse_ble_temperature_measurement(struct.pack("<BI", 0x04, _encode_float(365, -1)))
    with pytest.raises(BleSigProfileError, match="unknown Health Thermometer type code"):
        parse_ble_temperature_measurement(struct.pack("<BIB", 0x04, _encode_float(365, -1), 99))
    with pytest.raises(BleSigProfileError, match="unexpected trailing bytes"):
        parse_ble_temperature_measurement(struct.pack("<BIB", 0x00, _encode_float(365, -1), 0))

    # Battery 0x2A19
    assert parse_ble_battery_level(bytes([0])) == 0
    assert parse_ble_battery_level(bytes([87])) == 87
    assert parse_ble_battery_level(bytes([100])) == 100
    with pytest.raises(BleSigProfileError, match="exactly 1 byte"):
        parse_ble_battery_level(b"")
    with pytest.raises(BleSigProfileError, match="out of range"):
        parse_ble_battery_level(bytes([101]))

    # DIS 0x180A + pseudonymous SHA-256 serial hash
    assert parse_ble_dis_text(b"Nonin Medical\x00\x00") == "Nonin Medical"
    expected_hash = "sha256:" + hashlib.sha256(b"SN-987654").hexdigest()
    assert hash_ble_serial_number(b"SN-987654\x00") == expected_hash
    dis = parse_ble_device_information(
        manufacturer=b"Nonin",
        model=b"WristOx2",
        firmware=b"2.1.0",
        hardware_revision=b"RevB",
        software_revision=b"1.0",
        serial_number=b"SN-987654",
    )
    assert dis.manufacturer == "Nonin"
    assert dis.hardware_id_hash == expected_hash
    assert parse_ble_device_information().manufacturer is None

    with pytest.raises(BleSigProfileError, match="valid UTF-8"):
        parse_ble_dis_text(b"\xff\xfe")
    with pytest.raises(BleSigProfileError, match="1..256 characters"):
        parse_ble_dis_text(b"   \x00")
    with pytest.raises(BleSigProfileError, match="disallowed control"):
        parse_ble_dis_text(b"Model\x07X")


def test_ble_sig_signal_frames_projector_and_catalog() -> None:
    """Verify canonical SignalFrames, quality warnings, projector ingestion, and catalogue."""
    dis = parse_ble_device_information(
        manufacturer=b"Nonin",
        model=b"WristOx2",
        firmware=b"2.1.0",
        serial_number=b"RAW-SECRET-SERIAL",
    )
    spot_full = (
        struct.pack("<BHH", 0x1F, _encode_sfloat(975, -1), _encode_sfloat(64, 0))
        + struct.pack("<HBBBBB", 2026, 12, 6, 3, 15, 45)
        + struct.pack("<H", 0x0010)
        + bytes([0x01, 0x00, 0x00])
        + struct.pack("<H", _encode_sfloat(32, -1))
    )
    plx_frame = ble_plx_to_signal_frame(
        parse_ble_plx_spot_check(spot_full),
        stream_id="ble.plx",
        source_id="plx-1",
        epoch_id="ep-1",
        sequence=1,
        host_ticks_ns=1_000_000_000,
        device_info=dis,
    )
    assert plx_frame.schema_id == FRAME_SCHEMA_V1
    assert plx_frame.privacy_class is PrivacyClass.HEALTH
    assert plx_frame.source.source_kind == BLE_PLX_SOURCE_KIND
    assert plx_frame.source.hardware_id_hash is not None
    assert "RAW-SECRET-SERIAL" not in (plx_frame.source.hardware_id_hash or "")
    assert [c.measure_id for c in plx_frame.channels] == [
        "oximetry.spo2",
        "cardiac.hr",
        "oximetry.pai",
    ]
    assert {q.code for q in plx_frame.quality} == {
        "ble.plx_sensor_status_flag",
        "ble.plx_device_clock_unset",
    }

    plx_clean = ble_plx_to_signal_frame(
        parse_ble_plx_continuous(
            struct.pack("<BHH", 0x00, _encode_sfloat(98, 0), _encode_sfloat(70, 0))
        ),
        stream_id="ble.plx",
        source_id="plx-1",
        epoch_id="ep-1",
        sequence=2,
        host_ticks_ns=2_000_000_000,
    )
    assert len(plx_clean.channels) == 2
    assert plx_clean.quality == []
    assert plx_clean.time.uncertainty_ns == BLE_SIG_DEFAULT_UNCERTAINTY_NS

    temp_ok = ble_temperature_to_signal_frame(
        parse_ble_temperature_measurement(struct.pack("<BI", 0x00, _encode_float(3675, -2))),
        stream_id="ble.temp",
        source_id="hts-1",
        epoch_id="ep-1",
        sequence=1,
        host_ticks_ns=1_000_000_000,
        device_info=dis,
    )
    assert temp_ok.source.source_kind == BLE_THERMOMETER_SOURCE_KIND
    assert temp_ok.quality == []

    temp_warn = ble_temperature_to_signal_frame(
        parse_ble_temperature_measurement(struct.pack("<BI", 0x00, _encode_float(220, -1))),
        stream_id="ble.temp",
        source_id="hts-1",
        epoch_id="ep-1",
        sequence=2,
        host_ticks_ns=2_000_000_000,
    )
    assert temp_warn.quality[0].code == "ble.temp_out_of_physiological_band"
    assert temp_warn.quality[0].severity is QualitySeverity.WARNING

    bat_ok = ble_battery_to_signal_frame(
        85,
        stream_id="ble.battery",
        source_id="plx-1",
        epoch_id="ep-1",
        sequence=1,
        host_ticks_ns=1_000_000_000,
    )
    assert bat_ok.source.source_kind == BLE_BATTERY_SOURCE_KIND
    assert bat_ok.quality == []

    bat_low = ble_battery_to_signal_frame(
        10,
        stream_id="ble.battery",
        source_id="plx-1",
        epoch_id="ep-1",
        sequence=2,
        host_ticks_ns=2_000_000_000,
        device_info=dis,
    )
    assert bat_low.quality[0].code == "ble.battery_low"

    with pytest.raises(BleSigProfileError, match="0..100"):
        ble_battery_to_signal_frame(
            101, stream_id="ble.battery", source_id="s", epoch_id="e", sequence=1, host_ticks_ns=0
        )
    with pytest.raises(BleSigProfileError, match="0..100"):
        ble_battery_to_signal_frame(
            True, stream_id="ble.battery", source_id="s", epoch_id="e", sequence=1, host_ticks_ns=0
        )
    with pytest.raises(BleSigProfileError, match="non-negative integer"):
        ble_battery_to_signal_frame(
            50, stream_id="ble.battery", source_id="s", epoch_id="e", sequence=-1, host_ticks_ns=0
        )

    # Real ReferenceSensorProjector ingestion check
    projector = ReferenceSensorProjector()
    projector.configure_channel("ble.plx", 0, ChannelProjectionConfig(mode="auto"))
    projector.configure_channel("ble.temp", 0, ChannelProjectionConfig(mode="auto"))
    assert (
        projector.ingest_frame(plx_clean)["channels"][0]["resolved_mode"] == "causal_quadrature_pll"
    )
    assert (
        projector.ingest_frame(temp_ok)["channels"][0]["resolved_mode"] == "causal_quadrature_pll"
    )

    # Catalogue truth
    for dt in (DeviceType.GENERIC_BLE_PLX, DeviceType.GENERIC_BLE_THERMOMETER):
        info = DEVICE_CATALOG[dt]
        assert info.server_connectable is False
        assert info.integration is IntegrationStatus.ADAPTER_IMPLEMENTED_UNQUALIFIED
        assert [p.transport for p in info.paths] == [DeviceTransport.WEB_BLUETOOTH]
