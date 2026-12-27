# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unit Tests for Thermal BLE GATT, 4-Minute EGG & Sweat Microfluidics
"""Unit tests for greenTEG CORE V2.2, Cosinuss SIG GATT, 240 s EGG, and sweat microfluidics."""

from __future__ import annotations

import json
import math
import struct
import subprocess
import sys

import numpy as np
import pytest

from fluctara.devices.biochemical import (
    EGG_DEVICE_PROFILE,
    HIGH_SODIUM_LOSS_MG,
    HIGH_SODIUM_SWEAT_MMOL_L,
    MIN_EGG_DURATION_S,
    MODERATE_FLUID_LOSS_ML,
    SWEAT_DEVICE_PROFILES,
    analyse_egg,
    evaluate_sweat_microfluidics,
)
from fluctara.devices.thermal import (
    CORE_DATA_NOT_AVAILABLE,
    COSINUSS_DEVICE_PROFILE,
    GREENTEG_CORE_CHAR_UUID,
    GREENTEG_CORE_SERVICE_UUID,
    HYPERTHERMIA_ALERT_C,
    HYPOTHERMIA_ALERT_C,
    THERMAL_DEVICE_PROFILES,
    decode_ieee11073_float32,
    decode_ieee11073_sfloat16,
    parse_cosinuss_heart_rate_2a37,
    parse_cosinuss_perfusion_sfloat,
    parse_cosinuss_spo2_sfloat,
    parse_cosinuss_temperature_2a1c,
    parse_greenteg_core_gatt,
)


def _encode_float32(mantissa: int, exponent: int) -> int:
    """Pack signed 24-bit mantissa and signed 8-bit exponent into IEEE-11073 FLOAT32."""
    m_raw = mantissa & 0x00FFFFFF
    e_raw = exponent & 0xFF
    return (e_raw << 24) | m_raw


def _encode_sfloat16(mantissa: int, exponent: int) -> int:
    """Pack signed 12-bit mantissa and signed 4-bit exponent into IEEE-11073 SFLOAT16."""
    m_raw = mantissa & 0x0FFF
    e_raw = exponent & 0x0F
    return (e_raw << 12) | m_raw


def test_greenteg_core_spec_v22_table5_and_flag_combinations() -> None:
    """greenTEG CORE parser decodes Spec V2.2 Table 2–5 payloads, Fahrenheit, and 0x7FFF."""
    assert GREENTEG_CORE_SERVICE_UUID.endswith("97b514dae121")
    assert GREENTEG_CORE_CHAR_UUID.endswith("97b514dae121")
    assert len(THERMAL_DEVICE_PROFILES) == 2
    assert all(
        p.qualification_status == "ADAPTER_IMPLEMENTED_UNQUALIFIED" for p in THERMAL_DEVICE_PROFILES
    )

    # 1. greenTEG Connectivity Implementation Notes Table 5 worked example (flags 0x37)
    t5 = bytes([0x37]) + struct.pack("<hhhBBB", 3865, 3522, 47, 0x11, 0, 39)
    r5 = parse_greenteg_core_gatt(t5)
    assert r5.core_temp_c == pytest.approx(38.65, abs=1e-6)
    assert r5.skin_temp_c == pytest.approx(35.22, abs=1e-6)
    assert r5.core_reserved == 47
    assert r5.quality_index == 1
    assert r5.quality_label == "poor"
    assert r5.heart_rate_state == 1
    assert r5.heart_rate_bpm == 0
    assert r5.heat_strain_index == pytest.approx(3.9, abs=1e-6)
    assert r5.source_unit == "Cel"
    assert r5.hyperthermia_alert is True
    assert r5.hypothermia_alert is False

    # 2. Flags 0x04 (Quality & State valid only: good = 0x03)
    r_qs = parse_greenteg_core_gatt(bytes([0x04]) + struct.pack("<hB", 3710, 0x03))
    assert r_qs.core_temp_c == pytest.approx(37.10, abs=1e-6)
    assert r_qs.skin_temp_c is None
    assert r_qs.quality_index == 3
    assert r_qs.quality_label == "good"
    assert r_qs.heart_rate_state == 0
    assert r_qs.hyperthermia_alert is False

    # 3. Flags 0x05 (skin + Q&S 0x23: good, HR receiving state = 2)
    r_skin_qs = parse_greenteg_core_gatt(bytes([0x05]) + struct.pack("<hhB", 3710, 3300, 0x23))
    assert r_skin_qs.skin_temp_c == pytest.approx(33.00, abs=1e-6)
    assert r_skin_qs.quality_index == 3
    assert r_skin_qs.heart_rate_state == 2

    # 4. Flags 0x08 (Fahrenheit: 98.60 °F -> 37.00 °C)
    r_f = parse_greenteg_core_gatt(bytes([0x08]) + struct.pack("<h", 9860))
    assert r_f.core_temp_c == pytest.approx(37.0, abs=1e-6)
    assert r_f.source_unit == "[degF]"

    # 5. Flags 0x00 / 0x05 with 0x7FFF 'Data not available' sentinel and quality N/A (7)
    r_na = parse_greenteg_core_gatt(bytes([0x00]) + struct.pack("<h", CORE_DATA_NOT_AVAILABLE))
    assert r_na.core_temp_c is None
    assert r_na.hyperthermia_alert is False
    assert r_na.hypothermia_alert is False

    r_skin_na = parse_greenteg_core_gatt(
        bytes([0x05]) + struct.pack("<hhB", 3490, CORE_DATA_NOT_AVAILABLE, 0x07)
    )
    assert r_skin_na.core_temp_c == pytest.approx(34.90, abs=1e-6)
    assert r_skin_na.skin_temp_c is None
    assert r_skin_na.quality_index is None
    assert r_skin_na.quality_label == "not_available"
    assert r_skin_na.hypothermia_alert is True
    assert HYPOTHERMIA_ALERT_C == 35.0
    assert HYPERTHERMIA_ALERT_C == 38.5


def test_greenteg_core_refusals_fail_closed() -> None:
    """Malformed length, reserved bits, unassigned quality codes, and out-of-range temps fail."""
    with pytest.raises(ValueError, match="at least 3 bytes"):
        parse_greenteg_core_gatt(b"\x00\x01")
    with pytest.raises(ValueError, match="reserved flags"):
        parse_greenteg_core_gatt(bytes([0x40]) + struct.pack("<h", 3700))
    with pytest.raises(ValueError, match="does not match expected"):
        parse_greenteg_core_gatt(bytes([0x01]) + struct.pack("<h", 3700))
    with pytest.raises(ValueError, match="does not match expected"):
        parse_greenteg_core_gatt(bytes([0x00]) + struct.pack("<hB", 3700, 0))
    with pytest.raises(ValueError, match="Core body temperature"):
        parse_greenteg_core_gatt(bytes([0x00]) + struct.pack("<h", 4500))
    with pytest.raises(ValueError, match="Skin temperature"):
        parse_greenteg_core_gatt(bytes([0x01]) + struct.pack("<hh", 3700, 1000))
    with pytest.raises(ValueError, match="reserved bits"):
        parse_greenteg_core_gatt(bytes([0x04]) + struct.pack("<hB", 3700, 0x08))
    with pytest.raises(ValueError, match="reserved bits"):
        parse_greenteg_core_gatt(bytes([0x04]) + struct.pack("<hB", 3700, 0x40))
    with pytest.raises(ValueError, match="Unassigned"):
        parse_greenteg_core_gatt(bytes([0x04]) + struct.pack("<hB", 3700, 0x05))


def test_cosinuss_standard_sig_decoders_and_refusals() -> None:
    """Cosinuss parsers conform to SIG 0x2A1C FLOAT, 0x2A37 HRS, and IEEE-11073 SFLOAT16."""
    assert COSINUSS_DEVICE_PROFILE.qualification_status == "ADAPTER_IMPLEMENTED_UNQUALIFIED"

    # Reviewer probe exact bytes: 00 74 0e 00 fe -> 37.00 °C
    r_37 = parse_cosinuss_temperature_2a1c(bytes.fromhex("00740e00fe"))
    assert r_37.temperature_c == pytest.approx(37.00, abs=1e-6)
    assert r_37.source_unit == "Cel"
    assert r_37.temperature_type is None
    assert r_37.has_timestamp is False
    assert r_37.hyperthermia_alert is False
    assert r_37.hypothermia_alert is False

    # Fahrenheit + 7-byte timestamp + temperature type 'ear' (code 3)
    ts_7b = struct.pack("<HBBBBB", 2026, 12, 6, 12, 0, 0)
    p_f = bytes([0x07]) + struct.pack("<I", _encode_float32(10130, -2)) + ts_7b + bytes([3])
    r_f = parse_cosinuss_temperature_2a1c(p_f)
    assert r_f.temperature_c == pytest.approx(38.5, abs=1e-6)
    assert r_f.source_unit == "[degF]"
    assert r_f.temperature_type == "ear"
    assert r_f.has_timestamp is True
    assert r_f.hyperthermia_alert is True

    # Negative mantissa FLOAT32 & SFLOAT16 decode cleanly
    assert decode_ieee11073_float32(_encode_float32(-125, -1)) == pytest.approx(-12.5, abs=1e-6)
    assert decode_ieee11073_sfloat16(_encode_sfloat16(-25, -1)) == pytest.approx(-2.5, abs=1e-6)

    # 0x2A1C refusals
    with pytest.raises(ValueError, match=">= 5 bytes"):
        parse_cosinuss_temperature_2a1c(b"\x00\x01\x02")
    with pytest.raises(ValueError, match="does not match expected"):
        parse_cosinuss_temperature_2a1c(bytes.fromhex("00740e00fe00"))
    with pytest.raises(ValueError, match="outside"):
        parse_cosinuss_temperature_2a1c(
            bytes([0x00]) + struct.pack("<I", _encode_float32(2500, -2))
        )
    with pytest.raises(ValueError, match="Temperature Type"):
        parse_cosinuss_temperature_2a1c(bytes.fromhex("04740e00fe63"))
    with pytest.raises(ValueError, match="unsigned 32-bit"):
        decode_ieee11073_float32(-1)
    with pytest.raises(ValueError, match="reserved sentinel"):
        decode_ieee11073_float32(0x007FFFFF)
    with pytest.raises(ValueError, match="unsigned 16-bit"):
        decode_ieee11073_sfloat16(0x10000)
    with pytest.raises(ValueError, match="reserved sentinel"):
        decode_ieee11073_sfloat16(0x07FF)

    # 0x2A37 Heart Rate: 8-bit, contact unsupported
    hr8 = parse_cosinuss_heart_rate_2a37(bytes([0x00, 72]))
    assert hr8.heart_rate_bpm == 72
    assert hr8.sensor_contact_detected is None
    assert hr8.energy_expended_kj is None
    assert hr8.rr_intervals_ms == ()

    # 0x2A37 Heart Rate: 16-bit + contact detected + energy + 2 RR intervals
    hr16 = parse_cosinuss_heart_rate_2a37(bytes([0x1F]) + struct.pack("<HHHH", 128, 420, 512, 1024))
    assert hr16.heart_rate_bpm == 128
    assert hr16.sensor_contact_detected is True
    assert hr16.energy_expended_kj == 420
    assert hr16.rr_intervals_ms == pytest.approx((500.0, 1000.0), abs=1e-6)

    # 0x2A37 refusals
    with pytest.raises(ValueError, match=">= 2 bytes"):
        parse_cosinuss_heart_rate_2a37(b"\x00")
    with pytest.raises(ValueError, match="heart rate field"):
        parse_cosinuss_heart_rate_2a37(bytes([0x01, 70]))
    with pytest.raises(ValueError, match="outside"):
        parse_cosinuss_heart_rate_2a37(bytes([0x00, 10]))
    with pytest.raises(ValueError, match="energy expended"):
        parse_cosinuss_heart_rate_2a37(bytes([0x08, 70, 1]))
    with pytest.raises(ValueError, match="even bytes"):
        parse_cosinuss_heart_rate_2a37(bytes([0x10, 70, 1]))
    with pytest.raises(ValueError, match="trailing bytes"):
        parse_cosinuss_heart_rate_2a37(bytes([0x00, 70, 99]))

    # IEEE-11073 SFLOAT16 SpO2 & perfusion
    assert parse_cosinuss_spo2_sfloat(
        struct.pack("<H", _encode_sfloat16(985, -1))
    ) == pytest.approx(98.5, abs=1e-6)
    assert parse_cosinuss_perfusion_sfloat(
        struct.pack("<H", _encode_sfloat16(32, -1))
    ) == pytest.approx(3.2, abs=1e-6)
    with pytest.raises(ValueError, match="exactly 2 bytes"):
        parse_cosinuss_spo2_sfloat(b"\x00")
    with pytest.raises(ValueError, match="outside"):
        parse_cosinuss_spo2_sfloat(struct.pack("<H", _encode_sfloat16(40, 0)))
    with pytest.raises(ValueError, match="exactly 2 bytes"):
        parse_cosinuss_perfusion_sfloat(b"\x00\x01\x02")
    with pytest.raises(ValueError, match="outside"):
        parse_cosinuss_perfusion_sfloat(struct.pack("<H", _encode_sfloat16(150, 0)))


def test_egg_240s_resolution_and_band_edges() -> None:
    """EGG requires >= 240 s and cleanly separates bradygastria, normogastria, and tachygastria."""
    assert MIN_EGG_DURATION_S == 240.0
    assert EGG_DEVICE_PROFILE.qualification_status == "NOT_INTEGRATED"

    fs_hz = 4.0
    t = np.arange(int(240 * fs_hz), dtype=np.float64) / fs_hz

    def _wave(cpm: float) -> list[float]:
        return [float(v) for v in (100.0 * np.sin(2.0 * math.pi * (cpm / 60.0) * t))]

    # Exact edge waves over 240 s (1.5, 2.2, 3.0, 3.8, 4.5 cpm)
    r_brady = analyse_egg(_wave(1.5), sampling_rate_hz=fs_hz)
    assert r_brady.rhythm_regime == "bradygastria"
    assert r_brady.dominant_cpm == pytest.approx(1.5, abs=0.05)
    assert r_brady.bradygastria_power_fraction > 0.85

    r_low_normo = analyse_egg(_wave(2.2), sampling_rate_hz=fs_hz)
    assert r_low_normo.rhythm_regime == "normogastria"
    assert r_low_normo.normogastria_power_fraction > 0.85
    assert r_low_normo.bradygastria_power_fraction < 0.15

    r_mid_normo = analyse_egg(_wave(3.0), sampling_rate_hz=fs_hz)
    assert r_mid_normo.rhythm_regime == "normogastria"
    assert r_mid_normo.dominant_hz == pytest.approx(0.05, abs=0.002)
    assert r_mid_normo.normogastria_power_fraction > 0.95

    r_high_normo = analyse_egg(_wave(3.8), sampling_rate_hz=fs_hz)
    assert r_high_normo.rhythm_regime == "normogastria"
    assert r_high_normo.normogastria_power_fraction > 0.85
    assert r_high_normo.tachygastria_power_fraction < 0.15

    r_tachy = analyse_egg(_wave(4.5), sampling_rate_hz=fs_hz)
    assert r_tachy.rhythm_regime == "tachygastria"
    assert r_tachy.dominant_cpm == pytest.approx(4.5, abs=0.05)
    assert r_tachy.tachygastria_power_fraction > 0.85

    # Refusals: < 240 samples, bad rate, 60 s duration (< 240 s), NaN, flat
    with pytest.raises(ValueError, match="240 samples"):
        analyse_egg([1.0] * 100, sampling_rate_hz=1.0)
    with pytest.raises(ValueError, match=">= 1.0 Hz"):
        analyse_egg([1.0] * 300, sampling_rate_hz=0.5)
    with pytest.raises(ValueError, match="240.0 seconds"):
        analyse_egg([math.sin(i * 0.1) for i in range(240)], sampling_rate_hz=4.0)
    with pytest.raises(ValueError, match="finite"):
        bad = _wave(3.0)
        bad[10] = float("nan")
        analyse_egg(bad, sampling_rate_hz=fs_hz)
    with pytest.raises(ValueError, match="non-zero variance"):
        analyse_egg([5.0] * 960, sampling_rate_hz=fs_hz)


def test_sweat_microfluidics_states_and_refusals() -> None:
    """Sweat evaluation enforces cited thresholds and honestly marks profiles NOT_INTEGRATED."""
    assert HIGH_SODIUM_SWEAT_MMOL_L == 70.0
    assert HIGH_SODIUM_LOSS_MG == 1200.0
    assert MODERATE_FLUID_LOSS_ML == 750.0
    assert len(SWEAT_DEVICE_PROFILES) == 2
    assert all(p.qualification_status == "NOT_INTEGRATED" for p in SWEAT_DEVICE_PROFILES)

    eu = evaluate_sweat_microfluidics(
        sweat_rate_ml_h=400.0, sodium_mmol_l=35.0, fluid_loss_ml=400.0, potassium_mmol_l=4.5
    )
    assert eu.electrolyte_balance_state == "euhydrated"
    assert eu.estimated_sodium_loss_mg == pytest.approx(0.4 * 35.0 * 22.99, abs=1e-6)

    mod = evaluate_sweat_microfluidics(
        sweat_rate_ml_h=800.0, sodium_mmol_l=40.0, fluid_loss_ml=800.0
    )
    assert mod.electrolyte_balance_state == "moderate_electrolyte_depletion"

    hi_conc = evaluate_sweat_microfluidics(
        sweat_rate_ml_h=600.0, sodium_mmol_l=72.0, fluid_loss_ml=300.0
    )
    assert hi_conc.electrolyte_balance_state == "high_sodium_sweat_loss"

    hi_total = evaluate_sweat_microfluidics(
        sweat_rate_ml_h=1200.0, sodium_mmol_l=50.0, fluid_loss_ml=1200.0
    )
    assert hi_total.estimated_sodium_loss_mg > HIGH_SODIUM_LOSS_MG
    assert hi_total.electrolyte_balance_state == "high_sodium_sweat_loss"

    with pytest.raises(ValueError, match="sweat_rate_ml_h"):
        evaluate_sweat_microfluidics(sweat_rate_ml_h=-1.0, sodium_mmol_l=40.0, fluid_loss_ml=100.0)
    with pytest.raises(ValueError, match="sodium_mmol_l"):
        evaluate_sweat_microfluidics(
            sweat_rate_ml_h=400.0, sodium_mmol_l=200.0, fluid_loss_ml=100.0
        )
    with pytest.raises(ValueError, match="fluid_loss_ml"):
        evaluate_sweat_microfluidics(
            sweat_rate_ml_h=400.0, sodium_mmol_l=40.0, fluid_loss_ml=20_000.0
        )
    with pytest.raises(ValueError, match="potassium_mmol_l"):
        evaluate_sweat_microfluidics(
            sweat_rate_ml_h=400.0, sodium_mmol_l=40.0, fluid_loss_ml=100.0, potassium_mmol_l=50.0
        )


def test_thermal_biochem_router_defers_device_and_scipy_imports() -> None:
    """Importing the thermal-biochem router never eagerly imports fluctara.devices or SciPy."""
    script = (
        "import json, sys; "
        "import fluctara.api.v1.measure_qualification_thermal_biochem as mod; "
        "watched = ('fluctara.devices', 'scipy', 'brainflow', 'pylsl'); "
        "before = {k: any(m == k or m.startswith(k + '.') for m in sys.modules) for k in watched}; "
        "profiles = mod.thermal_biochem_profiles(); "
        "after = 'fluctara.devices.thermal.core_temp' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after, "
        "'thermal_count': len(profiles['thermal_profiles'])}))"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout.strip())
    assert data["before"] == {
        "fluctara.devices": False,
        "scipy": False,
        "brainflow": False,
        "pylsl": False,
    }
    assert data["after"] is True
    assert data["thermal_count"] == 2
