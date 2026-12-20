# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sensorics golden vector parity generator and drift guard
"""Generate and verify backend-authoritative multimodal and thermal sensorics golden fixtures.

Every device profile field, transport constant, parsed measurement output and invalid-input
refusal check in the frontend golden JSON fixtures (``sensorics-t8-golden.json`` and
``sensorics-t810-thermal-golden.json``) is derived live from :mod:`fluctara.devices` so any
backend change that shifts a wire parser, constant, profile or refusal immediately fails unit CI.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from functools import partial
from ipaddress import IPv4Address
from pathlib import Path
from typing import Any, TypedDict

from fluctara.devices.biochemical import SWEAT_DEVICE_PROFILES
from fluctara.devices.biochemical.egg import EGG_DEVICE_PROFILE
from fluctara.devices.cardiorespiratory import (
    BCG_DEVICE_PROFILES,
    CAPNOGRAPHY_DEVICE_PROFILES,
    MAX_LOCAL_BCG_RESPONSE_BYTES,
    RIP_DEVICE_PROFILES,
)
from fluctara.devices.cardiorespiratory.local_bcg import (
    parse_local_bcg_payload,
    validate_local_bcg_url,
)
from fluctara.devices.myography import (
    MAX_MOVELLA_PAYLOAD_BYTES,
    MIN_MOVELLA_PAYLOAD_BYTES,
    MOVELLA_MEASUREMENT_SERVICE_UUID,
    MOVELLA_MEDIUM_PAYLOAD_CHAR_UUID,
    SEMG_DEVICE_PROFILES,
)
from fluctara.devices.myography.movella_dot import (
    MOVELLA_DOT_PROFILE,
    parse_movella_dot_payload,
)
from fluctara.devices.ocular import (
    DEFAULT_GAZEPOINT_PORT,
    MAX_GAZEPOINT_LINE_BYTES,
    OCULAR_DEVICE_PROFILES,
)
from fluctara.devices.ocular.gazepoint_tcp import (
    GAZEPOINT_ENABLE_COMMANDS,
    parse_gazepoint_eye_3d_pupil_mm,
    parse_gazepoint_rec_line,
    validate_local_gazepoint_host,
)
from fluctara.devices.ocular.pupil_lsl import PupilGazeSample
from fluctara.devices.thermal import (
    CORE_DATA_NOT_AVAILABLE,
    COSINUSS_HEART_RATE_CHAR_UUID,
    COSINUSS_HRS_SERVICE_UUID,
    COSINUSS_HTS_SERVICE_UUID,
    COSINUSS_TEMPERATURE_CHAR_UUID,
    GREENTEG_CORE_CHAR_UUID,
    GREENTEG_CORE_SERVICE_UUID,
    HYPERTHERMIA_ALERT_C,
    HYPOTHERMIA_ALERT_C,
    MAX_CORE_TEMP_C,
    MAX_SKIN_TEMP_C,
    MIN_CORE_TEMP_C,
    MIN_SKIN_TEMP_C,
    THERMAL_DEVICE_PROFILES,
)
from fluctara.devices.thermal.core_temp import parse_greenteg_core_gatt
from fluctara.devices.thermal.cosinuss import (
    COSINUSS_DEVICE_PROFILE,
    decode_ieee11073_float32,
    decode_ieee11073_sfloat16,
    parse_cosinuss_heart_rate_2a37,
    parse_cosinuss_perfusion_sfloat,
    parse_cosinuss_spo2_sfloat,
    parse_cosinuss_temperature_2a1c,
)

MULTIMODAL_GOLDEN_FILENAME = "sensorics-t8-golden.json"
"""Filename of the multimodal ocular, sEMG, Movella DOT, RIP, capnography and BCG golden fixture."""

THERMAL_GOLDEN_FILENAME = "sensorics-t810-thermal-golden.json"
"""Filename of the thermal greenTEG CORE, Cosinuss BLE, EGG and sweat golden fixture."""

PINNED_MULTIMODAL_BE_COMMIT = "85edc821a69143dcfc506c57073e01c6894b2829"
"""Backend commit recorded inside ``fluctara-app/src/lib/fixtures/sensorics-t8-golden.json``."""

PINNED_THERMAL_BE_COMMIT = "3cc6fc25dc30bbc43ad89ce55875fc09d1d9d7d1"
"""Backend commit recorded inside ``sensorics-t810-thermal-golden.json``."""

EXPECTED_MULTIMODAL_GOLDEN_SHA256 = (
    "0eae8c317da76c262f1d012cd8c1ccbb3422c4aff4122c3481424c393e2e119a"
)
"""SHA-256 digest of the multimodal fixture at :data:`PINNED_MULTIMODAL_BE_COMMIT`."""

EXPECTED_THERMAL_GOLDEN_SHA256 = "70291e27c5caf606df65145ad9e312f1c8d7d1e0a75fe666a29e60abdb26b7cf"
"""SHA-256 digest of the thermal golden fixture at :data:`PINNED_THERMAL_BE_COMMIT`."""

_GAZEPOINT_EYE3D_VALID_LINES: tuple[str, ...] = (
    '<REC LPUPILD="0.0042" LPUPILV="1" RPUPILD="0.0044" RPUPILV="1" />',
    '<REC LPUPILD="0.0038" LPUPILV="1" />',
    '<REC RPUPILD="0.0051" RPUPILV="1" />',
    '<REC LPUPILD="0.0040" LPUPILV="0" RPUPILD="0.0045" RPUPILV="0.5" />',
    '<REC LPUPILD="0.0" LPUPILV="1" RPUPILD="-0.002" RPUPILV="1" />',
)

_GAZEPOINT_EYE3D_INVALID_LINES: tuple[str, ...] = (
    '<ACK ID="ENABLE_SEND_DATA" />',
    '<REC TIME="1.0" FPOGX="0.5" />',
    '<REC LPUPILD="0.004" />',
    '<REC LPUPILD="bad" LPUPILV="1" />',
    '<REC LPUPILD="nan" LPUPILV="1" />',
    "<REC " + " ".join(['A="1"'] * 800) + " />",
)

_GAZEPOINT_REC_VALID_CASES: tuple[tuple[str, str, dict[str, float]], ...] = (
    (
        "binocular_default_fov",
        '<REC TIME="12.5" FPOGX="0.75" FPOGY="0.25" FPOGV="1" '
        'LPUPILD="0.0042" LPUPILV="1" RPUPILD="0.0046" RPUPILV="1" />',
        {},
    ),
    (
        "binocular_custom_fov",
        '<REC TIME="1.0" FPOGX="0.80" FPOGY="0.10" FPOGV="1" '
        'LPUPILD="0.0035" LPUPILV="1" RPUPILD="0.0037" RPUPILV="1" />',
        {"approxFovHorizontalDeg": 60.0, "approxFovVerticalDeg": 40.0},
    ),
    (
        "binocular_physical_geometry_atan2",
        '<REC TIME="2.25" FPOGX="0.85" FPOGY="0.20" FPOGV="1" '
        'LPUPILD="0.0040" LPUPILV="1" RPUPILD="0.0044" RPUPILV="1" />',
        {"screenWidthM": 0.52, "screenHeightM": 0.29, "viewingDistanceM": 0.65},
    ),
    (
        "lpv_gates_left_eye_right_remains",
        '<REC TIME="3.0" FPOGX="0.50" FPOGY="0.50" FPOGV="1" '
        'LPUPILD="0.0040" LPUPILV="1" LPV="0" RPUPILD="0.0050" RPUPILV="1" RPV="1" />',
        {},
    ),
    (
        "rpv_gates_right_eye_left_remains",
        '<REC TIME="3.5" FPOGX="0.40" FPOGY="0.60" FPOGV="1" '
        'LPUPILD="0.0036" LPUPILV="1" LPV="1" RPUPILD="0.0050" RPUPILV="1" RPV="0" />',
        {},
    ),
    (
        "both_eyes_invalid_zero_pupil_zero_conf",
        '<REC TIME="4.0" FPOGX="0.50" FPOGY="0.50" FPOGV="1" '
        'LPUPILD="0.0040" LPUPILV="0" RPUPILD="0.0042" RPUPILV="0" />',
        {},
    ),
    (
        "fpogv_zero_sets_confidence_zero",
        '<REC TIME="5.0" FPOGX="0.50" FPOGY="0.50" FPOGV="0" '
        'LPUPILD="0.0040" LPUPILV="1" RPUPILD="0.0042" RPUPILV="1" />',
        {},
    ),
    (
        "extreme_fpog_clamped_to_90_deg",
        '<REC TIME="6.0" FPOGX="5.0" FPOGY="-5.0" FPOGV="1" '
        'LPUPILD="0.0040" LPUPILV="1" RPUPILD="0.0040" RPUPILV="1" />',
        {},
    ),
)

_GAZEPOINT_REC_INVALID_CASES: tuple[tuple[str, str, dict[str, float]], ...] = (
    (
        "negative_time",
        '<REC TIME="-0.1" FPOGX="0.5" FPOGY="0.5" FPOGV="1" '
        'LPUPILD="0.004" LPUPILV="1" RPUPILD="0.004" RPUPILV="1" />',
        {},
    ),
    (
        "missing_rpupilv",
        '<REC TIME="1.0" FPOGX="0.5" FPOGY="0.5" FPOGV="1" '
        'LPUPILD="0.004" LPUPILV="1" RPUPILD="0.004" />',
        {},
    ),
    (
        "non_numeric_fpogx",
        '<REC TIME="1.0" FPOGX="abc" FPOGY="0.5" FPOGV="1" '
        'LPUPILD="0.004" LPUPILV="1" RPUPILD="0.004" RPUPILV="1" />',
        {},
    ),
    (
        "nan_lpupild",
        '<REC TIME="1.0" FPOGX="0.5" FPOGY="0.5" FPOGV="1" '
        'LPUPILD="nan" LPUPILV="1" RPUPILD="0.004" RPUPILV="1" />',
        {},
    ),
    (
        "inf_time",
        '<REC TIME="inf" FPOGX="0.5" FPOGY="0.5" FPOGV="1" '
        'LPUPILD="0.004" LPUPILV="1" RPUPILD="0.004" RPUPILV="1" />',
        {},
    ),
    (
        "fov_out_of_range",
        '<REC TIME="1.0" FPOGX="0.5" FPOGY="0.5" FPOGV="1" '
        'LPUPILD="0.004" LPUPILV="1" RPUPILD="0.004" RPUPILV="1" />',
        {"approxFovHorizontalDeg": 200.0},
    ),
    (
        "partial_geometry",
        '<REC TIME="1.0" FPOGX="0.5" FPOGY="0.5" FPOGV="1" '
        'LPUPILD="0.004" LPUPILV="1" RPUPILD="0.004" RPUPILV="1" />',
        {"screenWidthM": 0.5},
    ),
    (
        "non_positive_geometry",
        '<REC TIME="1.0" FPOGX="0.5" FPOGY="0.5" FPOGV="1" '
        'LPUPILD="0.004" LPUPILV="1" RPUPILD="0.004" RPUPILV="1" />',
        {"screenWidthM": 0.5, "screenHeightM": 0.0, "viewingDistanceM": 0.6},
    ),
    ("not_rec_tag", '<SET ID="ENABLE_SEND_DATA" STATE="1" />', {}),
)

_GAZEPOINT_HOST_VALID_CASES: tuple[str, ...] = (
    "localhost",
    "  LOCALHOST  ",
    "127.0.0.1",
    "127.255.255.254",
    "10.0.0.5",
    "172.16.0.1",
    "172.31.255.254",
    "192.168.1.42",
    "::1",
    "fc00::1",
    "fd12:3456:789a::1",
)

_GAZEPOINT_HOST_INVALID_CASES: tuple[str, ...] = (
    "",
    "   ",
    "8.8.8.8",
    "172.15.255.255",
    "172.32.0.1",
    "169.254.1.1",
    str(IPv4Address(0)),  # the unspecified address
    "224.0.0.1",
    "fe80::1",
    "ff02::1",
    "::",
    "2001:4860:4860::8888",
    "gazepoint.local",
    "999.1.1.1",
)

_MOVELLA_VALID_CASES: tuple[tuple[str, str], ...] = (
    (
        "identity_32b",
        "40420f000000803f000000000000000000000000000000000000000000000000",
    ),
    (
        "general_3d_32b",
        "a02526009a99593f0000803e3333b3be9a99993e8fc2f53d6666e6bec3f51c41",
    ),
    (
        "non_unit_norm_1_08_36b",
        "00a92f00713d8a3f0000000000000000000000000000c0bf000010400000003f00010203",
    ),
    (
        "gimbal_lock_plus_90_32b",
        "00093d00f304353f00000000f304353f00000000000000000000000000000000",
    ),
    (
        "gimbal_lock_minus_90_32b",
        "404b4c00f304353f00000000f30435bf00000000000000000000000000000000",
    ),
    (
        "extended_40b",
        "ffffffff0000003f0000003f0000003f0000003f0000803f000000c000004040aaaaaaaaaaaaaaaa",
    ),
)

_MOVELLA_INVALID_CASES: tuple[tuple[str, str], ...] = (
    (
        "too_short_31b",
        "00000000000000000000000000000000000000000000000000000000000000",
    ),
    (
        "too_long_41b",
        "0000000000000000000000000000000000000000000000000000000000000000000000000000000000",
    ),
    (
        "nan_accel",
        "0a0000000000803f0000000000000000000000000000c07f0000000000000000",
    ),
    (
        "inf_quat",
        "0a0000000000807f000000000000000000000000000000000000000000000000",
    ),
    (
        "norm_too_small",
        "0a0000000000003f000000000000000000000000000000000000000000000000",
    ),
    (
        "norm_too_large",
        "0a0000000000a03f000000000000000000000000000000000000000000000000",
    ),
)

_BCG_VALID_CASES: tuple[tuple[str, dict[str, Any]], ...] = (
    (
        "occupied_with_samples",
        {
            "timestamp_s": 1700000000.5,
            "heart_rate_bpm": 62.5,
            "respiratory_rate_bpm": 12.0,
            "actigraphy_au": 1.25,
            "signal_quality": 0.94,
            "bed_occupied": True,
            "bcg_samples": [-0.5, 0.0, 1.25, -0.75],
        },
    ),
    (
        "unoccupied_defaults",
        {
            "timestamp_s": 0.0,
            "heart_rate_bpm": 0.0,
            "respiratory_rate_bpm": 0.0,
            "actigraphy_au": 0.0,
            "signal_quality": 0.0,
            "bed_occupied": False,
        },
    ),
    (
        "default_bed_occupied_true_and_upper_bounds",
        {
            "timestamp_s": 42.0,
            "heart_rate_bpm": 260.0,
            "respiratory_rate_bpm": 90.0,
            "actigraphy_au": 150.0,
            "signal_quality": 1.0,
        },
    ),
)

_BCG_INVALID_CASES: tuple[tuple[str, dict[str, Any]], ...] = (
    (
        "missing_timestamp_s",
        {
            "heart_rate_bpm": 60.0,
            "respiratory_rate_bpm": 12.0,
            "actigraphy_au": 0.5,
            "signal_quality": 0.9,
        },
    ),
    (
        "bool_heart_rate",
        {
            "timestamp_s": 10.0,
            "heart_rate_bpm": True,
            "respiratory_rate_bpm": 12.0,
            "actigraphy_au": 0.5,
            "signal_quality": 0.9,
        },
    ),
    (
        "string_actigraphy",
        {
            "timestamp_s": 10.0,
            "heart_rate_bpm": 60.0,
            "respiratory_rate_bpm": 12.0,
            "actigraphy_au": "0.5",
            "signal_quality": 0.9,
        },
    ),
    (
        "negative_timestamp",
        {
            "timestamp_s": -0.1,
            "heart_rate_bpm": 60.0,
            "respiratory_rate_bpm": 12.0,
            "actigraphy_au": 0.5,
            "signal_quality": 0.9,
        },
    ),
    (
        "negative_hr",
        {
            "timestamp_s": 10.0,
            "heart_rate_bpm": -1.0,
            "respiratory_rate_bpm": 12.0,
            "actigraphy_au": 0.5,
            "signal_quality": 0.9,
        },
    ),
    (
        "hr_over_260",
        {
            "timestamp_s": 10.0,
            "heart_rate_bpm": 260.1,
            "respiratory_rate_bpm": 12.0,
            "actigraphy_au": 0.5,
            "signal_quality": 0.9,
        },
    ),
    (
        "negative_rr",
        {
            "timestamp_s": 10.0,
            "heart_rate_bpm": 60.0,
            "respiratory_rate_bpm": -0.5,
            "actigraphy_au": 0.5,
            "signal_quality": 0.9,
        },
    ),
    (
        "rr_over_90",
        {
            "timestamp_s": 10.0,
            "heart_rate_bpm": 60.0,
            "respiratory_rate_bpm": 90.1,
            "actigraphy_au": 0.5,
            "signal_quality": 0.9,
        },
    ),
    (
        "negative_actigraphy",
        {
            "timestamp_s": 10.0,
            "heart_rate_bpm": 60.0,
            "respiratory_rate_bpm": 12.0,
            "actigraphy_au": -0.01,
            "signal_quality": 0.9,
        },
    ),
    (
        "quality_below_0",
        {
            "timestamp_s": 10.0,
            "heart_rate_bpm": 60.0,
            "respiratory_rate_bpm": 12.0,
            "actigraphy_au": 0.5,
            "signal_quality": -0.01,
        },
    ),
    (
        "quality_above_1",
        {
            "timestamp_s": 10.0,
            "heart_rate_bpm": 60.0,
            "respiratory_rate_bpm": 12.0,
            "actigraphy_au": 0.5,
            "signal_quality": 1.01,
        },
    ),
    (
        "non_bool_bed_occupied",
        {
            "timestamp_s": 10.0,
            "heart_rate_bpm": 60.0,
            "respiratory_rate_bpm": 12.0,
            "actigraphy_au": 0.5,
            "signal_quality": 0.9,
            "bed_occupied": 1,
        },
    ),
    (
        "non_array_samples",
        {
            "timestamp_s": 10.0,
            "heart_rate_bpm": 60.0,
            "respiratory_rate_bpm": 12.0,
            "actigraphy_au": 0.5,
            "signal_quality": 0.9,
            "bcg_samples": "bad",
        },
    ),
    (
        "bool_in_samples",
        {
            "timestamp_s": 10.0,
            "heart_rate_bpm": 60.0,
            "respiratory_rate_bpm": 12.0,
            "actigraphy_au": 0.5,
            "signal_quality": 0.9,
            "bcg_samples": [0.1, True],
        },
    ),
    (
        "string_in_samples",
        {
            "timestamp_s": 10.0,
            "heart_rate_bpm": 60.0,
            "respiratory_rate_bpm": 12.0,
            "actigraphy_au": 0.5,
            "signal_quality": 0.9,
            "bcg_samples": [0.1, "bad"],
        },
    ),
)

_BCG_URL_VALID_CASES: tuple[str, ...] = (
    "http://localhost:8080/bcg",
    "  https://127.0.0.1:8443/api/bcg?stream=1  ",
    "http://10.20.30.40/snapshot",
    "http://172.16.5.9:9000",
    "http://192.168.10.5/snapshot",
    "http://[::1]:8000/bcg",
    "http://[fd00::42]/bcg",
)

_BCG_URL_INVALID_CASES: tuple[str, ...] = (
    "ftp://localhost/bcg",
    "http:///bcg",
    "not-a-url",
    "http://8.8.8.8/bcg",
    "http://169.254.1.10/bcg",
    "http://0.0.0.0/bcg",
    "http://224.0.0.1/bcg",
    "http://emfit.example.com/bcg",
    "http://[fe80::1]/bcg",
    "http://[ff02::1]/bcg",
    "http://[::]/bcg",
)

_GREENTEG_VALID_CASES: tuple[tuple[str, str], ...] = (
    ("table5_worked_example_full_optional", "37190fc20d2f0011912d"),
    ("minimal_3byte_celsius_normal", "00740e"),
    ("hyperthermia_exact_boundary_38_50c", "000a0f"),
    ("hypothermia_exact_boundary_35_00c", "00ac0d"),
    ("celsius_lower_bound_30_00c_skin_15_00c", "01b80bdc05"),
    ("celsius_upper_bound_44_00c_skin_45_00c", "0130119411"),
    ("fahrenheit_core_98_60f_skin_91_40f", "098426b423"),
    ("core_data_not_available_0x7fff_with_skin", "01ff7fee0c"),
    ("skin_data_not_available_0x7fff", "017e0eff7f"),
    ("both_sentinels_0x7fff_fahrenheit", "09ff7fff7f"),
    ("quality_0_invalid_hrstate_0", "046f0e00"),
    ("quality_2_fair_hrstate_2_neg_reserved", "06830e88ff22"),
    ("quality_3_good_hrstate_3", "04880e33"),
    ("quality_4_excellent_with_hr_only", "14790e1444"),
    ("quality_7_not_available_with_hsi_only", "24740e070c"),
)

_GREENTEG_INVALID_CASES: tuple[tuple[str, str], ...] = (
    ("truncated_2_bytes", "0074"),
    ("reserved_flag_bit6", "40740e"),
    ("reserved_flag_bit7", "80740e"),
    ("length_too_short_for_skin_flag", "01740e"),
    ("length_trailing_byte", "00740e00"),
    ("core_below_min_29_99c", "00b70b"),
    ("core_above_max_44_01c", "003111"),
    ("skin_below_min_14_99c", "01740edb05"),
    ("skin_above_max_45_01c", "01740e9511"),
    ("qs_reserved_bit3_set", "04740e08"),
    ("qs_reserved_bit6_set", "04740e43"),
    ("qs_reserved_bit7_set", "04740e83"),
    ("qs_unassigned_code_5", "04740e05"),
    ("qs_unassigned_code_6", "04740e06"),
)

_IEEE_FLOAT32_VALID_CASES: tuple[tuple[str, int], ...] = (
    ("zero", 0),
    ("pos_mantissa_neg_exp_37_00", 4261416564),
    ("pos_mantissa_pos_exp_2500", 33554457),
    ("neg_mantissa_neg_exp_minus_12_34", 4278188846),
    ("neg_mantissa_pos_exp_minus_500", 50331643),
    ("reserved_mantissa_nonzero_exponent", 4269801471),
)

_IEEE_FLOAT32_INVALID_CASES: tuple[tuple[str, int], ...] = (
    ("negative_u32", -1),
    ("overflow_u32", 4294967296),
    ("sentinel_pos_inf", 8388606),
    ("sentinel_nan", 8388607),
    ("sentinel_nres", 8388608),
    ("sentinel_rfu", 8388609),
    ("sentinel_neg_inf", 8388610),
)

_IEEE_SFLOAT16_VALID_CASES: tuple[tuple[str, int], ...] = (
    ("zero", 0),
    ("pos_mantissa_neg_exp_98_0", 62420),
    ("pos_mantissa_pos_exp_120", 4108),
    ("neg_mantissa_neg_exp_minus_4_5", 65491),
    ("neg_mantissa_pos_exp_minus_30", 8189),
)

_IEEE_SFLOAT16_INVALID_CASES: tuple[tuple[str, int], ...] = (
    ("negative_u16", -1),
    ("overflow_u16", 65536),
    ("sentinel_pos_inf", 2046),
    ("sentinel_nan", 2047),
    ("sentinel_nres", 2048),
    ("sentinel_rfu", 2049),
    ("sentinel_neg_inf", 2050),
)

_COSINUSS_2A1C_VALID_CASES: tuple[tuple[str, str], ...] = (
    ("celsius_5byte_37_00c", "00740e00fe"),
    ("fahrenheit_5byte_98_60f", "01842600fe"),
    ("hyperthermia_38_50c", "000a0f00fe"),
    ("hypothermia_35_00c", "00ac0d00fe"),
    ("with_timestamp_no_type", "02600e00feea070c080c1e00"),
    ("with_timestamp_and_ear_type_fahrenheit", "07922700feea070c080c1e0003"),
    ("site_type_1", "045b0e00fe01"),
    ("site_type_2", "045b0e00fe02"),
    ("site_type_3", "045b0e00fe03"),
    ("site_type_4", "045b0e00fe04"),
    ("site_type_5", "045b0e00fe05"),
    ("site_type_6", "045b0e00fe06"),
    ("site_type_7", "045b0e00fe07"),
    ("site_type_8", "045b0e00fe08"),
    ("site_type_9", "045b0e00fe09"),
)

_COSINUSS_2A1C_INVALID_CASES: tuple[tuple[str, str], ...] = (
    ("truncated_4_bytes", "00740e00"),
    ("length_mismatch_missing_ts", "02740e00fe"),
    ("length_mismatch_extra_byte", "00740e00fe00"),
    ("reserved_nan_sentinel", "00ffff7f00"),
    ("below_min_29_90c", "00ae0b00fe"),
    ("above_max_44_10c", "003a1100fe"),
    ("unknown_type_code_0", "04740e00fe00"),
    ("unknown_type_code_10", "04740e00fe0a"),
)

_COSINUSS_2A37_VALID_CASES: tuple[tuple[str, str], ...] = (
    ("u8_hr_72_no_contact", "0048"),
    ("u8_hr_25_lower_bound_contact_false", "0419"),
    ("u16_hr_250_upper_bound_contact_true", "07fa00"),
    ("u8_hr_80_energy_expended", "0850a401"),
    ("u8_hr_60_rr_intervals", "103c00040002"),
    ("u16_hr_130_contact_energy_rr", "1f82005f00000320032c03"),
)

_COSINUSS_2A37_INVALID_CASES: tuple[tuple[str, str], ...] = (
    ("truncated_1_byte", "00"),
    ("truncated_u16_hr_2_bytes", "013c"),
    ("hr_below_25", "0018"),
    ("hr_above_250", "01fb00"),
    ("truncated_energy_field", "084801"),
    ("rr_flag_empty_payload", "1048"),
    ("rr_flag_odd_byte_count", "1048000401"),
    ("unexpected_trailing_byte_no_rr", "0048ff"),
)

_COSINUSS_SPO2_VALID_CASES: tuple[tuple[str, str], ...] = (
    ("spo2_98_0", "d4f3"),
    ("spo2_50_0_lower_bound", "f4f1"),
    ("spo2_100_0_upper_bound", "e8f3"),
)

_COSINUSS_SPO2_INVALID_CASES: tuple[tuple[str, str], ...] = (
    ("spo2_1_byte", "62"),
    ("spo2_3_bytes", "620000"),
    ("spo2_nan_sentinel", "ff07"),
    ("spo2_below_50", "f3f1"),
    ("spo2_above_100", "e9f3"),
)

_COSINUSS_PERFUSION_VALID_CASES: tuple[tuple[str, str], ...] = (
    ("perfusion_0_0_lower_bound", "0000"),
    ("perfusion_4_2", "2af0"),
    ("perfusion_100_0_upper_bound", "e8f3"),
)

_COSINUSS_PERFUSION_INVALID_CASES: tuple[tuple[str, str], ...] = (
    ("perfusion_1_byte", "2a"),
    ("perfusion_3_bytes", "2a0000"),
    ("perfusion_nan_sentinel", "ff07"),
    ("perfusion_negative", "ffff"),
    ("perfusion_above_100", "e9f3"),
)


def _require_refusal(case_label: str, operation: Callable[[], object]) -> None:
    """Assert that ``operation`` fails closed with ``ValueError`` or ``TypeError``."""
    try:
        operation()
    except ValueError, TypeError:
        return
    raise RuntimeError(
        f"Expected ValueError or TypeError for invalid sensorics golden case {case_label!r}."
    )


class _GazepointRecKwargs(TypedDict, total=False):
    """Optional keyword overrides forwarded to :func:`parse_gazepoint_rec_line`."""

    approx_fov_horizontal_deg: float
    approx_fov_vertical_deg: float
    screen_width_m: float | None
    screen_height_m: float | None
    viewing_distance_m: float | None


def _call_gazepoint_rec(line: str, options: Mapping[str, float]) -> PupilGazeSample:
    """Invoke :func:`parse_gazepoint_rec_line` forwarding only supplied option overrides."""
    kwargs: _GazepointRecKwargs = {}
    if "approxFovHorizontalDeg" in options:
        kwargs["approx_fov_horizontal_deg"] = options["approxFovHorizontalDeg"]
    if "approxFovVerticalDeg" in options:
        kwargs["approx_fov_vertical_deg"] = options["approxFovVerticalDeg"]
    if "screenWidthM" in options:
        kwargs["screen_width_m"] = options["screenWidthM"]
    if "screenHeightM" in options:
        kwargs["screen_height_m"] = options["screenHeightM"]
    if "viewingDistanceM" in options:
        kwargs["viewing_distance_m"] = options["viewingDistanceM"]
    return parse_gazepoint_rec_line(line, **kwargs)


def build_multimodal_golden(be_commit: str = PINNED_MULTIMODAL_BE_COMMIT) -> dict[str, Any]:
    """Derive the multimodal sensorics golden fixture dictionary live from ``fluctara.devices``.

    Parameters
    ----------
    be_commit : str
        Backend Git commit SHA embedded in the fixture provenance metadata.

    Returns
    -------
    dict[str, Any]
        JSON-serialisable fixture matching ``sensorics-t8-golden.json``.
    """
    for index, invalid_line in enumerate(_GAZEPOINT_EYE3D_INVALID_LINES):
        _require_refusal(
            f"gazepoint.eye3dInvalidLines[{index}]",
            partial(parse_gazepoint_eye_3d_pupil_mm, invalid_line),
        )
    for name, invalid_line, options in _GAZEPOINT_REC_INVALID_CASES:
        _require_refusal(
            f"gazepoint.recInvalidCases[{name}]",
            partial(_call_gazepoint_rec, invalid_line, options),
        )
    for bad_host in _GAZEPOINT_HOST_INVALID_CASES:
        _require_refusal(
            f"gazepoint.hostInvalidCases[{bad_host!r}]",
            partial(validate_local_gazepoint_host, bad_host),
        )
    for name, bad_hex in _MOVELLA_INVALID_CASES:
        _require_refusal(
            f"movellaDotCases.invalidHex[{name}]",
            partial(parse_movella_dot_payload, bytes.fromhex(bad_hex)),
        )
    for name, bad_payload in _BCG_INVALID_CASES:
        _require_refusal(
            f"localBcgCases.invalid[{name}]",
            partial(parse_local_bcg_payload, bad_payload),
        )
    for bad_url in _BCG_URL_INVALID_CASES:
        _require_refusal(
            f"localBcgCases.urlInvalidCases[{bad_url!r}]",
            partial(validate_local_bcg_url, bad_url),
        )

    rec_cases: list[dict[str, Any]] = []
    for name, line, options in _GAZEPOINT_REC_VALID_CASES:
        sample = _call_gazepoint_rec(line, options)
        rec_cases.append(
            {
                "name": name,
                "line": line,
                "options": dict(options),
                "expected": {
                    "timestampS": sample.timestamp_s,
                    "gazeAzimuthDeg": sample.gaze_azimuth_deg,
                    "gazeElevationDeg": sample.gaze_elevation_deg,
                    "pupilDiameterMm": sample.pupil_diameter_mm,
                    "confidence": sample.confidence,
                },
            }
        )

    movella_valid: list[dict[str, Any]] = []
    for name, raw_hex in _MOVELLA_VALID_CASES:
        imu = parse_movella_dot_payload(bytes.fromhex(raw_hex))
        movella_valid.append(
            {
                "name": name,
                "hex": raw_hex,
                "expected": {
                    "timestampUs": imu.timestamp_us,
                    "quatW": imu.quat_w,
                    "quatX": imu.quat_x,
                    "quatY": imu.quat_y,
                    "quatZ": imu.quat_z,
                    "freeAccelMS2": list(imu.free_accel_m_s2),
                    "rollDeg": imu.roll_deg,
                    "pitchDeg": imu.pitch_deg,
                    "yawDeg": imu.yaw_deg,
                },
            }
        )

    bcg_valid: list[dict[str, Any]] = []
    for name, payload in _BCG_VALID_CASES:
        frame = parse_local_bcg_payload(payload)
        bcg_valid.append(
            {
                "name": name,
                "payload": dict(payload),
                "expected": {
                    "timestampS": frame.timestamp_s,
                    "heartRateBpm": frame.heart_rate_bpm,
                    "respiratoryRateBpm": frame.respiratory_rate_bpm,
                    "actigraphyAu": frame.actigraphy_au,
                    "signalQuality": frame.signal_quality,
                    "bedOccupied": frame.bed_occupied,
                    "bcgSamples": list(frame.bcg_samples),
                },
            }
        )

    return {
        "source": (
            f"FLUCTARA backend commit {be_commit} \u2014 "
            "fluctara.devices.{ocular,myography,cardiorespiratory}"
        ),
        "beCommit": be_commit,
        "profiles": {
            "ocular": [
                {
                    "profileId": profile.profile_id,
                    "displayName": profile.display_name,
                    "nominalRateHz": profile.nominal_rate_hz,
                    "transport": profile.transport,
                    "videoPersistence": profile.video_persistence,
                    "qualificationStatus": profile.qualification_status,
                    "notes": profile.notes,
                }
                for profile in OCULAR_DEVICE_PROFILES
            ],
            "semg": [
                {
                    "profileId": profile.profile_id,
                    "displayName": profile.display_name,
                    "nominalRateHz": profile.nominal_rate_hz,
                    "transport": profile.transport,
                    "qualificationStatus": profile.qualification_status,
                }
                for profile in SEMG_DEVICE_PROFILES
            ],
            "movellaDot": {
                "serviceUuid": MOVELLA_MEASUREMENT_SERVICE_UUID,
                "characteristicUuid": MOVELLA_MEDIUM_PAYLOAD_CHAR_UUID,
                "minPayloadBytes": MIN_MOVELLA_PAYLOAD_BYTES,
                "maxPayloadBytes": MAX_MOVELLA_PAYLOAD_BYTES,
                "profile": {
                    "profileId": MOVELLA_DOT_PROFILE.profile_id,
                    "displayName": MOVELLA_DOT_PROFILE.display_name,
                    "nominalRateHz": MOVELLA_DOT_PROFILE.nominal_rate_hz,
                    "transport": MOVELLA_DOT_PROFILE.transport,
                    "serviceUuid": MOVELLA_DOT_PROFILE.service_uuid,
                    "characteristicUuid": MOVELLA_DOT_PROFILE.characteristic_uuid,
                    "qualificationStatus": MOVELLA_DOT_PROFILE.qualification_status,
                },
            },
            "rip": [
                {
                    "profileId": profile.profile_id,
                    "displayName": profile.display_name,
                    "channels": list(profile.channels),
                    "nominalRateHz": profile.nominal_rate_hz,
                    "transport": profile.transport,
                    "qualificationStatus": profile.qualification_status,
                }
                for profile in RIP_DEVICE_PROFILES
            ],
            "capnography": [
                {
                    "profileId": profile.profile_id,
                    "displayName": profile.display_name,
                    "nominalRateHz": profile.nominal_rate_hz,
                    "transport": profile.transport,
                    "qualificationStatus": profile.qualification_status,
                }
                for profile in CAPNOGRAPHY_DEVICE_PROFILES
            ],
            "bcg": [
                {
                    "profileId": profile.profile_id,
                    "displayName": profile.display_name,
                    "nominalRateHz": profile.nominal_rate_hz,
                    "transport": profile.transport,
                    "qualificationStatus": profile.qualification_status,
                }
                for profile in BCG_DEVICE_PROFILES
            ],
            "maxLocalBcgResponseBytes": MAX_LOCAL_BCG_RESPONSE_BYTES,
        },
        "gazepoint": {
            "defaultPort": DEFAULT_GAZEPOINT_PORT,
            "maxLineBytes": MAX_GAZEPOINT_LINE_BYTES,
            "enableCommandsUtf8": GAZEPOINT_ENABLE_COMMANDS.decode("utf-8"),
            "eye3dCases": [
                {
                    "line": line,
                    "expected": list(parse_gazepoint_eye_3d_pupil_mm(line)),
                }
                for line in _GAZEPOINT_EYE3D_VALID_LINES
            ],
            "eye3dInvalidLines": list(_GAZEPOINT_EYE3D_INVALID_LINES),
            "recCases": rec_cases,
            "recInvalidCases": [
                {"name": name, "line": line, "options": dict(options)}
                for name, line, options in _GAZEPOINT_REC_INVALID_CASES
            ],
            "hostValidCases": [
                {"host": host, "expected": validate_local_gazepoint_host(host)}
                for host in _GAZEPOINT_HOST_VALID_CASES
            ],
            "hostInvalidCases": list(_GAZEPOINT_HOST_INVALID_CASES),
        },
        "movellaDotCases": {
            "valid": movella_valid,
            "invalidHex": [
                {"name": name, "hex": raw_hex} for name, raw_hex in _MOVELLA_INVALID_CASES
            ],
        },
        "localBcgCases": {
            "valid": bcg_valid,
            "invalid": [
                {"name": name, "payload": dict(payload)} for name, payload in _BCG_INVALID_CASES
            ],
            "urlValidCases": [
                {"url": url, "expected": validate_local_bcg_url(url)}
                for url in _BCG_URL_VALID_CASES
            ],
            "urlInvalidCases": list(_BCG_URL_INVALID_CASES),
        },
    }


def render_multimodal_golden_json(be_commit: str = PINNED_MULTIMODAL_BE_COMMIT) -> str:
    """Render :func:`build_multimodal_golden` using the exact FE JSON formatting."""
    return json.dumps(build_multimodal_golden(be_commit), indent=2, ensure_ascii=False) + "\n"


def _require_thermal_refusals() -> None:
    """Check that every invalid thermal and biochemical vector is still refused."""
    for name, bad_hex in _GREENTEG_INVALID_CASES:
        _require_refusal(
            f"greentegCoreCases.invalidHex[{name}]",
            partial(parse_greenteg_core_gatt, bytes.fromhex(bad_hex)),
        )
    for name, bad_u32 in _IEEE_FLOAT32_INVALID_CASES:
        _require_refusal(
            f"ieee11073Cases.float32Invalid[{name}]",
            partial(decode_ieee11073_float32, bad_u32),
        )
    for name, bad_u16 in _IEEE_SFLOAT16_INVALID_CASES:
        _require_refusal(
            f"ieee11073Cases.sfloat16Invalid[{name}]",
            partial(decode_ieee11073_sfloat16, bad_u16),
        )
    for name, bad_hex in _COSINUSS_2A1C_INVALID_CASES:
        _require_refusal(
            f"cosinuss2a1cCases.invalidHex[{name}]",
            partial(parse_cosinuss_temperature_2a1c, bytes.fromhex(bad_hex)),
        )
    for name, bad_hex in _COSINUSS_2A37_INVALID_CASES:
        _require_refusal(
            f"cosinuss2a37Cases.invalidHex[{name}]",
            partial(parse_cosinuss_heart_rate_2a37, bytes.fromhex(bad_hex)),
        )
    for name, bad_hex in _COSINUSS_SPO2_INVALID_CASES:
        _require_refusal(
            f"cosinussSfloatMetricCases.spo2InvalidHex[{name}]",
            partial(parse_cosinuss_spo2_sfloat, bytes.fromhex(bad_hex)),
        )
    for name, bad_hex in _COSINUSS_PERFUSION_INVALID_CASES:
        _require_refusal(
            f"cosinussSfloatMetricCases.perfusionInvalidHex[{name}]",
            partial(parse_cosinuss_perfusion_sfloat, bytes.fromhex(bad_hex)),
        )


def build_thermal_golden(
    be_commit: str = PINNED_THERMAL_BE_COMMIT,
) -> dict[str, Any]:
    """Derive the thermal/biochemical golden fixture live from ``fluctara.devices``.

    Parameters
    ----------
    be_commit : str
        Backend Git commit SHA embedded in the fixture provenance metadata.

    Returns
    -------
    dict[str, Any]
        JSON-serialisable fixture matching ``sensorics-t810-thermal-golden.json``.
    """
    _require_thermal_refusals()

    greenteg_valid: list[dict[str, Any]] = []
    for name, raw_hex in _GREENTEG_VALID_CASES:
        reading = parse_greenteg_core_gatt(bytes.fromhex(raw_hex))
        greenteg_valid.append(
            {
                "name": name,
                "hex": raw_hex,
                "expected": {
                    "coreTempC": reading.core_temp_c,
                    "skinTempC": reading.skin_temp_c,
                    "coreReserved": reading.core_reserved,
                    "qualityIndex": reading.quality_index,
                    "qualityLabel": reading.quality_label,
                    "heartRateState": reading.heart_rate_state,
                    "heartRateBpm": reading.heart_rate_bpm,
                    "heatStrainIndex": reading.heat_strain_index,
                    "sourceUnit": reading.source_unit,
                    "hyperthermiaAlert": reading.hyperthermia_alert,
                    "hypothermiaAlert": reading.hypothermia_alert,
                },
            }
        )

    cosinuss_2a1c_valid: list[dict[str, Any]] = []
    for name, raw_hex in _COSINUSS_2A1C_VALID_CASES:
        temp_reading = parse_cosinuss_temperature_2a1c(bytes.fromhex(raw_hex))
        cosinuss_2a1c_valid.append(
            {
                "name": name,
                "hex": raw_hex,
                "expected": {
                    "temperatureC": temp_reading.temperature_c,
                    "sourceUnit": temp_reading.source_unit,
                    "temperatureType": temp_reading.temperature_type,
                    "hasTimestamp": temp_reading.has_timestamp,
                    "hyperthermiaAlert": temp_reading.hyperthermia_alert,
                    "hypothermiaAlert": temp_reading.hypothermia_alert,
                },
            }
        )

    cosinuss_2a37_valid: list[dict[str, Any]] = []
    for name, raw_hex in _COSINUSS_2A37_VALID_CASES:
        hr_reading = parse_cosinuss_heart_rate_2a37(bytes.fromhex(raw_hex))
        cosinuss_2a37_valid.append(
            {
                "name": name,
                "hex": raw_hex,
                "expected": {
                    "heartRateBpm": hr_reading.heart_rate_bpm,
                    "sensorContactDetected": hr_reading.sensor_contact_detected,
                    "energyExpendedKj": hr_reading.energy_expended_kj,
                    "rrIntervalsMs": list(hr_reading.rr_intervals_ms),
                },
            }
        )

    return {
        "source": (
            f"FLUCTARA backend commit {be_commit} \u2014 fluctara.devices.{{thermal,biochemical}}"
        ),
        "beCommit": be_commit,
        "constants": {
            "greentegCoreServiceUuid": GREENTEG_CORE_SERVICE_UUID,
            "greentegCoreCharUuid": GREENTEG_CORE_CHAR_UUID,
            "coreDataNotAvailable": CORE_DATA_NOT_AVAILABLE,
            "minCoreTempC": MIN_CORE_TEMP_C,
            "maxCoreTempC": MAX_CORE_TEMP_C,
            "minSkinTempC": MIN_SKIN_TEMP_C,
            "maxSkinTempC": MAX_SKIN_TEMP_C,
            "hyperthermiaAlertC": HYPERTHERMIA_ALERT_C,
            "hypothermiaAlertC": HYPOTHERMIA_ALERT_C,
            "cosinussHtsServiceUuid": COSINUSS_HTS_SERVICE_UUID,
            "cosinussTemperatureCharUuid": COSINUSS_TEMPERATURE_CHAR_UUID,
            "cosinussHrsServiceUuid": COSINUSS_HRS_SERVICE_UUID,
            "cosinussHeartRateCharUuid": COSINUSS_HEART_RATE_CHAR_UUID,
        },
        "profiles": {
            "thermal": [
                {
                    "profileId": profile.profile_id,
                    "displayName": profile.display_name,
                    "nominalRateHz": profile.nominal_rate_hz,
                    "transport": profile.transport,
                    "qualificationStatus": profile.qualification_status,
                }
                for profile in THERMAL_DEVICE_PROFILES
            ],
            "cosinuss": {
                "profileId": COSINUSS_DEVICE_PROFILE.profile_id,
                "displayName": COSINUSS_DEVICE_PROFILE.display_name,
                "nominalRateHz": COSINUSS_DEVICE_PROFILE.nominal_rate_hz,
                "transport": COSINUSS_DEVICE_PROFILE.transport,
                "qualificationStatus": COSINUSS_DEVICE_PROFILE.qualification_status,
            },
            "egg": {
                "profileId": EGG_DEVICE_PROFILE.profile_id,
                "displayName": EGG_DEVICE_PROFILE.display_name,
                "nominalRateHz": EGG_DEVICE_PROFILE.nominal_rate_hz,
                "transport": EGG_DEVICE_PROFILE.transport,
                "qualificationStatus": EGG_DEVICE_PROFILE.qualification_status,
            },
            "sweat": [
                {
                    "profileId": profile.profile_id,
                    "displayName": profile.display_name,
                    "nominalRateHz": profile.nominal_rate_hz,
                    "transport": profile.transport,
                    "qualificationStatus": profile.qualification_status,
                }
                for profile in SWEAT_DEVICE_PROFILES
            ],
        },
        "greentegCoreCases": {
            "valid": greenteg_valid,
            "invalidHex": [
                {"name": name, "hex": raw_hex} for name, raw_hex in _GREENTEG_INVALID_CASES
            ],
        },
        "ieee11073Cases": {
            "float32Valid": [
                {
                    "name": name,
                    "rawU32": raw_u32,
                    "expected": decode_ieee11073_float32(raw_u32),
                }
                for name, raw_u32 in _IEEE_FLOAT32_VALID_CASES
            ],
            "float32Invalid": [
                {"name": name, "rawU32": raw_u32} for name, raw_u32 in _IEEE_FLOAT32_INVALID_CASES
            ],
            "sfloat16Valid": [
                {
                    "name": name,
                    "rawU16": raw_u16,
                    "expected": decode_ieee11073_sfloat16(raw_u16),
                }
                for name, raw_u16 in _IEEE_SFLOAT16_VALID_CASES
            ],
            "sfloat16Invalid": [
                {"name": name, "rawU16": raw_u16} for name, raw_u16 in _IEEE_SFLOAT16_INVALID_CASES
            ],
        },
        "cosinuss2a1cCases": {
            "valid": cosinuss_2a1c_valid,
            "invalidHex": [
                {"name": name, "hex": raw_hex} for name, raw_hex in _COSINUSS_2A1C_INVALID_CASES
            ],
        },
        "cosinuss2a37Cases": {
            "valid": cosinuss_2a37_valid,
            "invalidHex": [
                {"name": name, "hex": raw_hex} for name, raw_hex in _COSINUSS_2A37_INVALID_CASES
            ],
        },
        "cosinussSfloatMetricCases": {
            "spo2Valid": [
                {
                    "name": name,
                    "hex": raw_hex,
                    "expected": parse_cosinuss_spo2_sfloat(bytes.fromhex(raw_hex)),
                }
                for name, raw_hex in _COSINUSS_SPO2_VALID_CASES
            ],
            "spo2InvalidHex": [
                {"name": name, "hex": raw_hex} for name, raw_hex in _COSINUSS_SPO2_INVALID_CASES
            ],
            "perfusionValid": [
                {
                    "name": name,
                    "hex": raw_hex,
                    "expected": parse_cosinuss_perfusion_sfloat(bytes.fromhex(raw_hex)),
                }
                for name, raw_hex in _COSINUSS_PERFUSION_VALID_CASES
            ],
            "perfusionInvalidHex": [
                {"name": name, "hex": raw_hex}
                for name, raw_hex in _COSINUSS_PERFUSION_INVALID_CASES
            ],
        },
    }


def render_thermal_golden_json(
    be_commit: str = PINNED_THERMAL_BE_COMMIT,
) -> str:
    """Render :func:`build_thermal_golden` using the exact FE JSON formatting."""
    return json.dumps(build_thermal_golden(be_commit), indent=2, ensure_ascii=True) + "\n"


def verify_sensor_digests(
    *,
    expected_multimodal_sha256: str = EXPECTED_MULTIMODAL_GOLDEN_SHA256,
    expected_thermal_sha256: str = EXPECTED_THERMAL_GOLDEN_SHA256,
) -> tuple[str, str]:
    """Verify live backend golden outputs against their pinned frontend fixture SHA-256 digests.

    Parameters
    ----------
    expected_multimodal_sha256 : str
        Expected SHA-256 hex digest for ``sensorics-t8-golden.json``.
    expected_thermal_sha256 : str
        Expected SHA-256 hex digest for ``sensorics-t810-thermal-golden.json``.

    Returns
    -------
    tuple[str, str]
        Measured ``(multimodal_sha256, thermal_sha256)`` digests when both match.

    Raises
    ------
    ValueError
        If either rendered fixture diverges from its expected SHA-256 digest.
    """
    multimodal_sha256 = hashlib.sha256(render_multimodal_golden_json().encode("utf-8")).hexdigest()
    if multimodal_sha256 != expected_multimodal_sha256:
        raise ValueError(
            f"{MULTIMODAL_GOLDEN_FILENAME} drifted: expected SHA-256 {expected_multimodal_sha256}, "
            f"measured {multimodal_sha256}. Regenerate and synchronise fluctara-app fixtures."
        )
    thermal_sha256 = hashlib.sha256(render_thermal_golden_json().encode("utf-8")).hexdigest()
    if thermal_sha256 != expected_thermal_sha256:
        raise ValueError(
            f"{THERMAL_GOLDEN_FILENAME} drifted: expected SHA-256 {expected_thermal_sha256}, "
            f"measured {thermal_sha256}. Regenerate and synchronise fluctara-app fixtures."
        )
    return multimodal_sha256, thermal_sha256


def _read_fixture_bytes_and_commit(path: Path) -> tuple[bytes, str]:
    """Read a golden JSON file as raw bytes and extract its non-empty ``beCommit`` string."""
    if not path.is_file():
        raise FileNotFoundError(f"Missing sensorics golden fixture: {path}")
    raw_bytes = path.read_bytes()
    parsed = json.loads(raw_bytes.decode("utf-8"))
    if not isinstance(parsed, dict):
        raise ValueError(f"Expected JSON object in {path.name}.")
    be_commit = parsed.get("beCommit")
    if not isinstance(be_commit, str) or not be_commit.strip():
        raise ValueError(f"Expected non-empty string 'beCommit' in {path.name}.")
    return raw_bytes, be_commit


def verify_sensor_fixtures(
    fixtures_dir: Path,
    *,
    expected_multimodal_be_commit: str = PINNED_MULTIMODAL_BE_COMMIT,
    expected_thermal_be_commit: str = PINNED_THERMAL_BE_COMMIT,
) -> tuple[str, str]:
    """Verify read-only raw-byte parity and pinned ``beCommit`` revisions in ``fixtures_dir``.

    Parameters
    ----------
    fixtures_dir : Path
        Directory containing ``sensorics-t8-golden.json`` and
        ``sensorics-t810-thermal-golden.json``.
    expected_multimodal_be_commit : str
        Pinned backend Git revision required in ``sensorics-t8-golden.json``.
    expected_thermal_be_commit : str
        Pinned backend Git revision required in ``sensorics-t810-thermal-golden.json``.

    Returns
    -------
    tuple[str, str]
        SHA-256 digests of the verified raw on-disk ``(multimodal, thermal)`` fixture bytes.

    Raises
    ------
    ValueError
        If either fixture is malformed, carries an unpinned ``beCommit``, or differs in raw
        bytes (including line endings) from live backend generation.

    Notes
    -----
    ``FileNotFoundError`` — If either fixture file is missing.
    """
    multimodal_path = fixtures_dir / MULTIMODAL_GOLDEN_FILENAME
    thermal_path = fixtures_dir / THERMAL_GOLDEN_FILENAME

    multimodal_bytes, multimodal_commit = _read_fixture_bytes_and_commit(multimodal_path)
    if multimodal_commit != expected_multimodal_be_commit:
        raise ValueError(
            f"{multimodal_path} has unpinned beCommit {multimodal_commit!r}; "
            f"expected {expected_multimodal_be_commit!r}."
        )
    expected_multimodal_bytes = render_multimodal_golden_json(expected_multimodal_be_commit).encode(
        "utf-8"
    )
    if multimodal_bytes != expected_multimodal_bytes:
        raise ValueError(
            f"{multimodal_path} raw bytes differ from live backend generation "
            f"for commit {multimodal_commit}."
        )

    thermal_bytes, thermal_commit = _read_fixture_bytes_and_commit(thermal_path)
    if thermal_commit != expected_thermal_be_commit:
        raise ValueError(
            f"{thermal_path} has unpinned beCommit {thermal_commit!r}; "
            f"expected {expected_thermal_be_commit!r}."
        )
    expected_thermal_bytes = render_thermal_golden_json(expected_thermal_be_commit).encode("utf-8")
    if thermal_bytes != expected_thermal_bytes:
        raise ValueError(
            f"{thermal_path} raw bytes differ from live backend generation "
            f"for commit {thermal_commit}."
        )

    return (
        hashlib.sha256(multimodal_bytes).hexdigest(),
        hashlib.sha256(thermal_bytes).hexdigest(),
    )


def resolve_sibling_frontend_fixtures_dir(backend_repo_root: Path) -> Path | None:
    """Locate sibling ``../fluctara-app/src/lib/fixtures`` when ``../fluctara-app`` exists.

    Parameters
    ----------
    backend_repo_root : Path
        Root directory of the ``FLUCTARA`` backend checkout.

    Returns
    -------
    Path | None
        Expected fixtures directory inside ``../fluctara-app`` whenever a sibling frontend
        checkout directory exists, or ``None`` only when ``../fluctara-app`` is absent.
    """
    frontend_root = backend_repo_root.resolve().parent / "fluctara-app"
    if not frontend_root.exists():
        return None
    return frontend_root / "src" / "lib" / "fixtures"


def verify_optional_sibling_frontend_fixtures(backend_repo_root: Path) -> bool:
    """Verify sibling frontend golden fixtures read-only when a sibling checkout is present.

    Parameters
    ----------
    backend_repo_root : Path
        Root directory of the ``FLUCTARA`` backend checkout.

    Returns
    -------
    bool
        ``True`` when sibling fixtures were found and verified byte-for-byte; ``False`` when no
        sibling ``fluctara-app`` checkout exists (for example in standalone backend CI).
    """
    sibling = resolve_sibling_frontend_fixtures_dir(backend_repo_root)
    if sibling is None:
        return False
    verify_sensor_fixtures(sibling)
    return True


# Existing Python consumers can continue to import the original public names.
T8_GOLDEN_FILENAME = MULTIMODAL_GOLDEN_FILENAME
T810_THERMAL_GOLDEN_FILENAME = THERMAL_GOLDEN_FILENAME
PINNED_T8_BE_COMMIT = PINNED_MULTIMODAL_BE_COMMIT
PINNED_T810_THERMAL_BE_COMMIT = PINNED_THERMAL_BE_COMMIT
EXPECTED_T8_GOLDEN_SHA256 = EXPECTED_MULTIMODAL_GOLDEN_SHA256
EXPECTED_T810_THERMAL_GOLDEN_SHA256 = EXPECTED_THERMAL_GOLDEN_SHA256


def build_sensorics_t8_golden(be_commit: str = PINNED_T8_BE_COMMIT) -> dict[str, Any]:
    """Build the multimodal sensor fixture under its original public name."""
    return build_multimodal_golden(be_commit)


def render_sensorics_t8_golden_json(be_commit: str = PINNED_T8_BE_COMMIT) -> str:
    """Render the multimodal JSON fixture for existing callers."""
    return render_multimodal_golden_json(be_commit)


def build_sensorics_t810_thermal_golden(
    be_commit: str = PINNED_T810_THERMAL_BE_COMMIT,
) -> dict[str, Any]:
    """Build the thermal fixture under its original public name."""
    return build_thermal_golden(be_commit)


def render_sensorics_t810_thermal_golden_json(
    be_commit: str = PINNED_T810_THERMAL_BE_COMMIT,
) -> str:
    """Render the thermal JSON fixture for existing callers."""
    return render_thermal_golden_json(be_commit)


def verify_backend_golden_digests(
    *,
    expected_t8_sha256: str = EXPECTED_T8_GOLDEN_SHA256,
    expected_t810_sha256: str = EXPECTED_T810_THERMAL_GOLDEN_SHA256,
) -> tuple[str, str]:
    """Accept the original keyword names for :func:`verify_sensor_digests`."""
    return verify_sensor_digests(
        expected_multimodal_sha256=expected_t8_sha256,
        expected_thermal_sha256=expected_t810_sha256,
    )


def verify_frontend_fixtures_dir(
    fixtures_dir: Path,
    *,
    expected_t8_be_commit: str = PINNED_T8_BE_COMMIT,
    expected_t810_be_commit: str = PINNED_T810_THERMAL_BE_COMMIT,
) -> tuple[str, str]:
    """Accept the original keyword names for :func:`verify_sensor_fixtures`."""
    return verify_sensor_fixtures(
        fixtures_dir,
        expected_multimodal_be_commit=expected_t8_be_commit,
        expected_thermal_be_commit=expected_t810_be_commit,
    )
