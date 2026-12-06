# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Polar PMD binary parser, EDR extractor, and SensorProjector parity tests
"""Unit tests for Polar H10 & Verity Sense PMD codecs, EDR extraction, and projection."""

from __future__ import annotations

import math
import struct

import numpy as np
import pytest

from fluctara.contracts.frames import QualitySeverity, TimeRole
from fluctara.devices.sensor_projector import ChannelProjectionConfig, ReferenceSensorProjector
from fluctara.devices.wearables.polar import (
    POLAR_ECG_SAMPLE_RATE_HZ,
    POLAR_EDR_SAMPLE_RATE_HZ,
    POLAR_PMD_CONTROL_POINT_UUID,
    POLAR_PMD_DATA_UUID,
    POLAR_PMD_SERVICE_UUID,
    POLAR_PMD_TYPE_ACC,
    POLAR_PMD_TYPE_ECG,
    POLAR_PMD_TYPE_PPG,
    POLAR_PMD_TYPE_PPI,
    POLAR_PPI_MAX_PLAUSIBLE_MS,
    POLAR_PPI_MIN_PLAUSIBLE_MS,
    POLAR_VERITY_ACC_SAMPLE_RATE_HZ,
    POLAR_VERITY_PPG_SAMPLE_RATE_HZ,
    ParsedPolarAccFrame,
    ParsedPolarEcgFrame,
    ParsedPolarPpgFrame,
    ParsedPolarPpiFrame,
    PolarEdrExtractor,
    build_polar_start_acc_command,
    build_polar_start_ecg_command,
    build_polar_start_ppg_command,
    build_polar_start_ppi_command,
    build_polar_stop_command,
    decode_signed_int24_le,
    parse_polar_pmd_control_response,
    parse_polar_pmd_frame,
    polar_acc_to_signal_frame,
    polar_ecg_to_signal_frame,
    polar_edr_to_signal_frame,
    polar_frame_to_signal_frame,
    polar_ppg_to_signal_frame,
    polar_ppi_to_signal_frame,
)


def _encode_int24_le(value: int) -> bytes:
    unsigned = value + 0x1000000 if value < 0 else value
    return bytes((unsigned & 0xFF, (unsigned >> 8) & 0xFF, (unsigned >> 16) & 0xFF))


def _pmd_packet(measurement_type: int, timestamp_ns: int, frame_type: int, payload: bytes) -> bytes:
    return struct.pack("<BQB", measurement_type, timestamp_ns, frame_type) + payload


def test_polar_pmd_uuids_and_command_builders_match_sdk_layout() -> None:
    """PMD GATT UUIDs and start/stop wire commands match the Polar BLE SDK layout."""
    assert POLAR_PMD_SERVICE_UUID == "fb005c80-02e7-f387-1cad-8acd2d8df0c8"
    assert POLAR_PMD_CONTROL_POINT_UUID == "fb005c81-02e7-f387-1cad-8acd2d8df0c8"
    assert POLAR_PMD_DATA_UUID == "fb005c82-02e7-f387-1cad-8acd2d8df0c8"
    assert POLAR_ECG_SAMPLE_RATE_HZ == 130
    assert POLAR_VERITY_PPG_SAMPLE_RATE_HZ == 55
    assert POLAR_VERITY_ACC_SAMPLE_RATE_HZ == 52

    assert build_polar_start_ecg_command() == bytes(
        (0x02, 0x00, 0x00, 0x01, 0x82, 0x00, 0x01, 0x01, 0x0E, 0x00)
    )
    # CHANNELS (0x04) encodes a 1-byte uint8 value -> 13 bytes total.
    assert build_polar_start_ppg_command() == bytes(
        (0x02, 0x01, 0x00, 0x01, 0x37, 0x00, 0x01, 0x01, 0x16, 0x00, 0x04, 0x01, 0x04)
    )
    assert build_polar_start_ppg_command(135, 22, 4) == bytes(
        (0x02, 0x01, 0x00, 0x01, 0x87, 0x00, 0x01, 0x01, 0x16, 0x00, 0x04, 0x01, 0x04)
    )
    assert build_polar_start_acc_command(200, 8, 16) == bytes(
        (0x02, 0x02, 0x00, 0x01, 0xC8, 0x00, 0x01, 0x01, 0x10, 0x00, 0x02, 0x01, 0x08, 0x00)
    )
    assert build_polar_start_acc_command(52, 8, 16) == bytes(
        (0x02, 0x02, 0x00, 0x01, 0x34, 0x00, 0x01, 0x01, 0x10, 0x00, 0x02, 0x01, 0x08, 0x00)
    )
    assert build_polar_start_ppi_command() == bytes((0x02, 0x03))
    assert build_polar_stop_command(POLAR_PMD_TYPE_ECG) == bytes((0x03, 0x00))
    assert build_polar_stop_command(POLAR_PMD_TYPE_PPG) == bytes((0x03, 0x01))
    assert build_polar_stop_command(POLAR_PMD_TYPE_ACC) == bytes((0x03, 0x02))
    assert build_polar_stop_command(POLAR_PMD_TYPE_PPI) == bytes((0x03, 0x03))


def test_parse_polar_pmd_control_response_and_refusals() -> None:
    """Control-point 0xF0 responses decode known and unknown status codes and fail closed."""
    ok = parse_polar_pmd_control_response(bytes((0xF0, 0x02, 0x01, 0x00)))
    assert ok.ok is True
    assert ok.status_name == "SUCCESS"
    assert ok.op_code == 2 and ok.measurement_type == 1

    bad = parse_polar_pmd_control_response(bytes((0xF0, 0x02, 0x02, 0x03)))
    assert bad.ok is False and bad.status_name == "NOT_SUPPORTED"

    unknown = parse_polar_pmd_control_response(bytes((0xF0, 0x02, 0x00, 0x7F)))
    assert unknown.ok is False and unknown.status_name == "UNKNOWN_0x7f"

    with pytest.raises(ValueError, match="Invalid Polar PMD control-point"):
        parse_polar_pmd_control_response(bytes((0x01, 0x02)))
    with pytest.raises(ValueError, match="Invalid Polar PMD control-point"):
        parse_polar_pmd_control_response(bytes((0xF1, 0x02, 0x00, 0x00)))


def test_parse_polar_pmd_ecg_and_acc_golden_vectors_match_typescript() -> None:
    """ECG 24-bit and ACC raw/delta golden vectors match polar-pmd.test.ts byte for byte."""
    samples = [0, 1250, -1250, 8388607, -8388608, -1, 32768]
    payload = b"".join(_encode_int24_le(s) for s in samples)
    ts = 720_000_000_000_000_000
    ecg = parse_polar_pmd_frame(_pmd_packet(POLAR_PMD_TYPE_ECG, ts, 0x00, payload))
    assert isinstance(ecg, ParsedPolarEcgFrame)
    assert ecg.timestamp_ns == ts
    assert ecg.sample_rate_hz == 130
    assert list(ecg.samples_uv) == samples
    assert decode_signed_int24_le(b"\xff\xff\xff", 0) == -1

    # Raw 8-bit, 16-bit, 24-bit ACC
    ts_acc = 1_000_000_000
    acc8 = parse_polar_pmd_frame(
        _pmd_packet(POLAR_PMD_TYPE_ACC, ts_acc, 0x00, bytes((10, 0xF6, 100))),
        acc_sample_rate_hz=25,
    )
    assert isinstance(acc8, ParsedPolarAccFrame)
    assert acc8.axes_mg == ((10,), (-10,), (100,))

    acc16 = parse_polar_pmd_frame(
        _pmd_packet(POLAR_PMD_TYPE_ACC, ts_acc, 0x01, struct.pack("<hhh", 1000, -500, 980)),
        acc_sample_rate_hz=52,
    )
    assert isinstance(acc16, ParsedPolarAccFrame)
    assert acc16.axes_mg == ((1000,), (-500,), (980,))

    acc24 = parse_polar_pmd_frame(
        _pmd_packet(
            POLAR_PMD_TYPE_ACC,
            ts_acc,
            0x02,
            _encode_int24_le(512) + _encode_int24_le(-1024) + _encode_int24_le(2048),
        ),
        acc_sample_rate_hz=200,
    )
    assert isinstance(acc24, ParsedPolarAccFrame)
    assert acc24.axes_mg == ((512,), (-1024,), (2048,))

    # Delta ACC 0x81, 0x80 (with factor), 0x82
    delta_81 = struct.pack("<hhh", 100, -200, 1000) + bytes((4, 1, 0xD2, 0x01))
    f_d81 = parse_polar_pmd_frame(
        _pmd_packet(POLAR_PMD_TYPE_ACC, ts_acc, 0x81, delta_81), acc_sample_rate_hz=50
    )
    assert isinstance(f_d81, ParsedPolarAccFrame)
    assert f_d81.axes_mg == ((100, 102), (-200, -203), (1000, 1001))

    delta_80 = struct.pack("<hhh", -1000, 500, 980) + bytes((4, 0))
    f_d80 = parse_polar_pmd_frame(
        _pmd_packet(POLAR_PMD_TYPE_ACC, ts_acc, 0x80, delta_80),
        acc_sample_rate_hz=50,
        acc_factor=2,
    )
    assert isinstance(f_d80, ParsedPolarAccFrame)
    assert f_d80.axes_mg == ((-2000,), (1000,), (1960,))

    delta_82 = _encode_int24_le(1) + _encode_int24_le(-2) + _encode_int24_le(3) + bytes((4, 0))
    f_d82 = parse_polar_pmd_frame(
        _pmd_packet(POLAR_PMD_TYPE_ACC, ts_acc, 0x82, delta_82), acc_sample_rate_hz=200
    )
    assert isinstance(f_d82, ParsedPolarAccFrame)
    assert f_d82.axes_mg == ((1,), (-2,), (3,))


def test_parse_polar_pmd_ppg_and_ppi_golden_vectors_and_projector_gating() -> None:
    """Verity Sense PPG/PPI vectors match TypeScript and gate invalid beats in SensorProjector."""
    ts = 5_000_000_000
    raw_ppg_payload = b"".join(_encode_int24_le(v) for v in (100000, -50000, 25000, 1200))
    f_raw_ppg = parse_polar_pmd_frame(
        _pmd_packet(POLAR_PMD_TYPE_PPG, ts, 0x00, raw_ppg_payload),
        ppg_sample_rate_hz=55,
    )
    assert isinstance(f_raw_ppg, ParsedPolarPpgFrame)
    assert f_raw_ppg.channels == ((100000,), (-50000,), (25000,), (1200,))

    delta_ppg_payload = b"".join(_encode_int24_le(v) for v in (1000, 2000, 3000, 400)) + bytes(
        (4, 1, 0xE3, 0xC1)
    )
    f_delta_ppg = parse_polar_pmd_frame(
        _pmd_packet(POLAR_PMD_TYPE_PPG, ts, 0x80, delta_ppg_payload),
        ppg_sample_rate_hz=135,
        ppg_factor=2,
    )
    assert isinstance(f_delta_ppg, ParsedPolarPpgFrame)
    assert f_delta_ppg.sample_rate_hz == 135
    assert f_delta_ppg.channels == (
        (2000, 2006),
        (4000, 3996),
        (6000, 6002),
        (800, 792),
    )

    # PPI: clean beat (0x06), blocker beat (0x07), skin contact lost (0x04), unsupported (0x00)
    clean_ppi = parse_polar_pmd_frame(
        _pmd_packet(POLAR_PMD_TYPE_PPI, 0, 0x00, struct.pack("<BHHB", 68, 882, 14, 0x06))
    )
    assert isinstance(clean_ppi, ParsedPolarPpiFrame)
    assert clean_ppi.samples[0].valid is True
    assert clean_ppi.samples[0].skin_contact_supported is True
    assert clean_ppi.samples[0].skin_contact_status is True
    assert clean_ppi.samples[0].blocker is False

    dirty_ppi = parse_polar_pmd_frame(
        _pmd_packet(
            POLAR_PMD_TYPE_PPI,
            0,
            0x00,
            struct.pack("<BHHB", 72, 830, 45, 0x07) + struct.pack("<BHHB", 0, 950, 90, 0x04),
        )
    )
    assert isinstance(dirty_ppi, ParsedPolarPpiFrame)
    assert [s.valid for s in dirty_ppi.samples] == [False, False]

    no_contact_ppi = parse_polar_pmd_frame(
        _pmd_packet(POLAR_PMD_TYPE_PPI, 0, 0x00, struct.pack("<BHHB", 60, 1000, 10, 0x00))
    )
    assert isinstance(no_contact_ppi, ParsedPolarPpiFrame)
    assert no_contact_ppi.samples[0].valid is True

    # Canonical SignalFrame conversion + real ReferenceSensorProjector verification
    clean_frame = polar_ppi_to_signal_frame(
        clean_ppi,
        stream_id="ble.polar_verity.ppi",
        source_id="vs-1",
        epoch_id="ep-vs",
        sequence=1,
        ticks_ns=1000,
    )
    assert clean_frame.time.role is TimeRole.HOST_RECEIVE
    assert [c.measure_id for c in clean_frame.channels] == [
        "cardiac.ppi_ibi",
        "cardiac.ppi_error",
        "cardiac.hr",
    ]
    assert clean_frame.quality == []

    dirty_frame = polar_frame_to_signal_frame(
        dirty_ppi,
        stream_id="ble.polar_verity.ppi",
        source_id="vs-1",
        epoch_id="ep-vs",
        sequence=2,
        ticks_ns=2000,
    )
    assert [(q.code, q.severity, q.channel_index) for q in dirty_frame.quality] == [
        ("polar.ppi_blocker", QualitySeverity.INVALID, 0),
        ("polar.ppi_skin_contact_lost", QualitySeverity.INVALID, 0),
    ]

    # Out-of-range PPI intervals (e.g. Polar SDK 1 ms synthetic vector or 2500 ms) fail plausibility
    assert POLAR_PPI_MIN_PLAUSIBLE_MS == 250
    assert POLAR_PPI_MAX_PLAUSIBLE_MS == 2000
    oor_ppi = parse_polar_pmd_frame(
        _pmd_packet(
            POLAR_PMD_TYPE_PPI,
            0,
            0x00,
            struct.pack("<BHHB", 60, 1, 0, 0x00) + struct.pack("<BHHB", 24, 2500, 10, 0x06),
        )
    )
    assert isinstance(oor_ppi, ParsedPolarPpiFrame)
    assert [s.ppi_ms for s in oor_ppi.samples] == [1, 2500]
    assert [s.valid for s in oor_ppi.samples] == [False, False]
    oor_frame = polar_ppi_to_signal_frame(
        oor_ppi,
        stream_id="ble.polar_verity.ppi",
        source_id="vs-1",
        epoch_id="ep-vs",
        sequence=8,
    )
    assert [(q.code, q.severity, q.channel_index) for q in oor_frame.quality] == [
        ("polar.ppi_out_of_range", QualitySeverity.INVALID, 0),
    ]

    projector = ReferenceSensorProjector()
    projector.configure_channel(
        "ble.polar_verity.ppi",
        0,
        ChannelProjectionConfig(mode="auto", kuramoto_obs_idx=0),
    )
    clean_proj = projector.ingest_frame(clean_frame)
    assert clean_proj["channels"][0]["resolved_mode"] == "interval_beat_to_phase"
    assert clean_proj["channels"][0]["quality"] > 0.0

    dirty_proj = projector.ingest_frame(dirty_frame)
    assert dirty_proj["channels"][0]["quality"] == 0.0
    assert dirty_proj["channels"][0]["tier"] == "inactive"

    # PPG projection resolves to causal_quadrature_pll
    ppg_frame = polar_frame_to_signal_frame(
        f_delta_ppg,
        stream_id="ble.polar_verity.ppg",
        source_id="vs-1",
        epoch_id="ep-vs",
        sequence=3,
        origin_timestamp_ns=ts,
    )
    assert ppg_frame.source.model == "Verity Sense"
    assert ppg_frame.time.ticks == 0
    projector.configure_channel(
        "ble.polar_verity.ppg",
        0,
        ChannelProjectionConfig(mode="auto", kuramoto_obs_idx=1),
    )
    ppg_proj = projector.ingest_frame(ppg_frame)
    assert ppg_proj["channels"][0]["resolved_mode"] == "causal_quadrature_pll"

    # Dispatch helper covers ECG and ACC as well
    ecg_parsed = parse_polar_pmd_frame(
        _pmd_packet(POLAR_PMD_TYPE_ECG, ts, 0x00, _encode_int24_le(100) + _encode_int24_le(-50))
    )
    ecg_frame = polar_frame_to_signal_frame(
        ecg_parsed,
        stream_id="ble.polar_pmd.ecg",
        source_id="h10",
        epoch_id="ep-1",
        sequence=4,
    )
    assert ecg_frame.channels[0].measure_id == "cardiac.ecg"
    assert isinstance(ecg_parsed, ParsedPolarEcgFrame)
    assert (
        polar_ecg_to_signal_frame(
            ecg_parsed,
            stream_id="ble.polar_pmd.ecg",
            source_id="h10",
            epoch_id="ep-1",
            sequence=4,
        ).sample_count
        == 2
    )

    acc_parsed = parse_polar_pmd_frame(
        _pmd_packet(POLAR_PMD_TYPE_ACC, ts, 0x01, struct.pack("<hhh", 1, 2, 980)),
        acc_sample_rate_hz=52,
    )
    acc_frame = polar_frame_to_signal_frame(
        acc_parsed,
        stream_id="ble.polar_verity.acc",
        source_id="vs-1",
        epoch_id="ep-vs",
        sequence=5,
        origin_timestamp_ns=ts,
        model="Verity Sense",
    )
    assert acc_frame.source.model == "Verity Sense"
    assert len(acc_frame.channels) == 3
    assert isinstance(acc_parsed, ParsedPolarAccFrame)
    assert (
        polar_acc_to_signal_frame(
            acc_parsed,
            stream_id="ble.polar_pmd.acc",
            source_id="h10",
            epoch_id="ep-1",
            sequence=6,
        ).source.model
        == "H10"
    )
    assert (
        polar_ppg_to_signal_frame(
            f_raw_ppg,
            stream_id="ble.polar_verity.ppg",
            source_id="vs-1",
            epoch_id="ep-vs",
            sequence=7,
        ).sample_count
        == 1
    )


def test_parse_polar_pmd_frame_fails_closed_on_malformed_inputs() -> None:
    """Truncated, misaligned, or unsupported Polar PMD packets raise ValueError."""
    with pytest.raises(ValueError, match="at least 10"):
        parse_polar_pmd_frame(bytes(5))
    with pytest.raises(ValueError, match="ECG frame type"):
        parse_polar_pmd_frame(_pmd_packet(POLAR_PMD_TYPE_ECG, 0, 0x01, bytes(3)))
    with pytest.raises(ValueError, match="multiple of 3"):
        parse_polar_pmd_frame(_pmd_packet(POLAR_PMD_TYPE_ECG, 0, 0x00, bytes(2)))
    with pytest.raises(ValueError, match="PPG frame type"):
        parse_polar_pmd_frame(_pmd_packet(POLAR_PMD_TYPE_PPG, 0, 0x01, bytes(12)))
    with pytest.raises(ValueError, match="multiple of 12"):
        parse_polar_pmd_frame(_pmd_packet(POLAR_PMD_TYPE_PPG, 0, 0x00, bytes(3)))
    with pytest.raises(ValueError, match="delta PPG frame truncated"):
        parse_polar_pmd_frame(_pmd_packet(POLAR_PMD_TYPE_PPG, 0, 0x80, bytes(3)))
    with pytest.raises(ValueError, match="ACC frame type"):
        parse_polar_pmd_frame(_pmd_packet(POLAR_PMD_TYPE_ACC, 0, 0x05, bytes(3)))
    with pytest.raises(ValueError, match="stride"):
        parse_polar_pmd_frame(_pmd_packet(POLAR_PMD_TYPE_ACC, 0, 0x01, bytes(2)))
    with pytest.raises(ValueError, match="delta ACC frame truncated"):
        parse_polar_pmd_frame(_pmd_packet(POLAR_PMD_TYPE_ACC, 0, 0x81, bytes(2)))
    with pytest.raises(ValueError, match="invalid bit width"):
        parse_polar_pmd_frame(
            _pmd_packet(POLAR_PMD_TYPE_ACC, 0, 0x80, bytes((1, 2, 3, 4, 5, 6, 0, 1)))
        )
    with pytest.raises(ValueError, match="bitstream truncated"):
        parse_polar_pmd_frame(
            _pmd_packet(POLAR_PMD_TYPE_ACC, 0, 0x80, bytes((1, 2, 3, 4, 5, 6, 8, 5, 0)))
        )
    with pytest.raises(ValueError, match="PPI frame type"):
        parse_polar_pmd_frame(_pmd_packet(POLAR_PMD_TYPE_PPI, 0, 0x02, bytes(6)))
    with pytest.raises(ValueError, match="multiple of 6"):
        parse_polar_pmd_frame(_pmd_packet(POLAR_PMD_TYPE_PPI, 0, 0x00, bytes(5)))
    with pytest.raises(ValueError, match="measurement type"):
        parse_polar_pmd_frame(_pmd_packet(0x09, 0, 0x00, bytes(1)))


def test_polar_edr_extractor_recovers_respiratory_modulation_and_projects() -> None:
    """PolarEdrExtractor recovers 0.2 Hz respiratory swings, is chunk-invariant, and projects."""
    with pytest.raises(ValueError, match="above 30 Hz"):
        PolarEdrExtractor(30.0)
    with pytest.raises(ValueError, match="above 30 Hz"):
        PolarEdrExtractor(math.nan)
    with pytest.raises(ValueError, match="must be finite"):
        PolarEdrExtractor(130).ingest([100.0, math.inf])

    # Ring growth above 32 samples at 250 Hz
    assert PolarEdrExtractor(250).ingest([0.0, 10.0, 0.0]) == []

    fs = 130
    total = fs * 14
    ecg = [0.0] * total
    for beat in range(14):
        center = round((beat + 0.5) * fs)
        amp = 1000.0 + 280.0 * math.sin(2.0 * math.pi * 0.2 * (center / fs))
        if center - 2 >= 0 and center + 2 < total:
            ecg[center - 2] = -0.15 * amp
            ecg[center - 1] = 0.45 * amp
            ecg[center] = amp
            ecg[center + 1] = -0.35 * amp
            ecg[center + 2] = 0.05 * amp

    whole = PolarEdrExtractor(fs).ingest(ecg)
    assert len(whole) >= 10
    assert max(whole) > 80.0
    assert min(whole) < -80.0

    chunked_ext = PolarEdrExtractor(fs)
    chunked: list[float] = []
    for i in range(0, len(ecg), 23):
        chunked.extend(chunked_ext.ingest(ecg[i : i + 23]))
    assert chunked == whole

    # Recovery after spike + >2 s pause (exercises running_peak decay)
    gap = [0.0] * (fs * 5)
    gap[20] = 5000.0
    gap[fs * 4] = 400.0
    gap[fs * 4 + 1] = -120.0
    assert isinstance(PolarEdrExtractor(fs).ingest(gap), list)

    edr_frame = polar_edr_to_signal_frame(
        whole[:8],
        stream_id="ble.polar_pmd.edr",
        source_id="h10",
        epoch_id="ep-1",
        sequence=1,
        ticks_ns=12345,
    )
    assert edr_frame.sampling_rate.numerator_hz == POLAR_EDR_SAMPLE_RATE_HZ == 4
    assert edr_frame.sampling_rate.denominator == 1
    assert edr_frame.channels[0].measure_id == "respiration.edr"
    assert edr_frame.channels[0].unit_ucum == "uV"
    projector = ReferenceSensorProjector()
    projector.configure_channel(
        "ble.polar_pmd.edr",
        0,
        ChannelProjectionConfig(mode="auto", kuramoto_obs_idx=2),
    )
    proj = projector.ingest_frame(edr_frame)
    assert proj["channels"][0]["resolved_mode"] == "causal_quadrature_pll"

    # Multi-heart-rate frequency invariance: 0.25 Hz respiratory modulation must recover 0.25 Hz
    # at the frame's declared 4 Hz uniform rate across 60, 90, and 120 bpm.
    resp_hz = 0.25
    seconds = 120
    n_samples = fs * seconds
    t_arr = np.arange(n_samples, dtype=np.float64) / fs
    for hr_bpm in (60, 90, 120):
        ecg_hr = np.zeros(n_samples, dtype=np.float64)
        for beat_t in np.arange(0.5, seconds - 0.5, 60.0 / hr_bpm):
            amp = 1000.0 * (1.0 + 0.2 * math.sin(2.0 * math.pi * resp_hz * float(beat_t)))
            ecg_hr += amp * np.exp(-0.5 * ((t_arr - float(beat_t)) / 0.012) ** 2)
        edr_uniform = PolarEdrExtractor(fs).ingest(ecg_hr.tolist())
        frame_hr = polar_edr_to_signal_frame(
            edr_uniform,
            stream_id="ble.polar_pmd.edr",
            source_id="h10",
            epoch_id="ep-hr",
            sequence=hr_bpm,
        )
        declared_hz = frame_hr.sampling_rate.numerator_hz / frame_hr.sampling_rate.denominator
        assert declared_hz == pytest.approx(4.0)
        vals = np.asarray(frame_hr.samples.values, dtype=np.float64)
        spec = np.abs(np.fft.rfft(vals - vals.mean(), n=4096))
        freqs = np.fft.rfftfreq(4096, d=1.0 / declared_hz)
        peak_hz = float(freqs[int(np.argmax(spec[1:])) + 1])
        assert abs(peak_hz - resp_hz) <= 0.015, (
            f"HR {hr_bpm} bpm recovered {peak_hz:.4f} Hz instead of {resp_hz} Hz"
        )
