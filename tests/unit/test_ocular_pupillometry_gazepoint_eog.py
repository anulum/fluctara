# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unit Tests for Ocular Sensorics (Pupillometry, Gazepoint TCP & EOG)
"""Real-surface unit tests for infrared pupillometry, Gazepoint Open Gaze v2.0 TCP, and EOG."""

from __future__ import annotations

import contextlib
import math
import re
import socket
import socketserver
import threading

import numpy as np
import pytest

from fluctara.devices.errors import LocalHardwareRuntimeRequiredError
from fluctara.devices.ocular import (
    GAZEPOINT_ENABLE_COMMANDS,
    MAX_GAZEPOINT_LINE_BYTES,
    MAX_GAZEPOINT_READ_BYTES,
    OCULAR_DEVICE_PROFILES,
    TONIC_DILATION_LOGISTIC_SLOPE_PER_MM,
    OcularLslSchemaError,
    PupilGazeSample,
    analyse_pupillometry,
    extract_eog_events,
    parse_gazepoint_eye_3d_pupil_mm,
    parse_gazepoint_rec_line,
    read_local_gazepoint_tcp_samples,
    resolve_ocular_lsl_channel_map,
    validate_local_gazepoint_host,
)
from fluctara.devices.ocular.pupil_lsl import (
    MAX_OCULAR_LSL_XML_BYTES,
    MAX_OCULAR_LSL_XML_DEPTH,
    MAX_OCULAR_LSL_XML_NODES,
    _row_to_sample,
)

_SET_CMD_RE = re.compile(r'<SET\s+ID="(ENABLE_SEND_[A-Z_]+)"\s+STATE="1"\s*/>')


def _uniform_samples(pupil_mm: float, count: int = 10, dt_s: float = 0.05) -> list[PupilGazeSample]:
    return [
        PupilGazeSample(
            timestamp_s=i * dt_s,
            gaze_azimuth_deg=0.0,
            gaze_elevation_deg=0.0,
            pupil_diameter_mm=pupil_mm,
            confidence=1.0,
        )
        for i in range(count)
    ]


def _make_lsl_xml(channels: list[tuple[str, str | None]]) -> str:
    parts = ["<info><desc><channels>"]
    for label, unit in channels:
        unit_xml = f"<unit>{unit}</unit>" if unit is not None else ""
        parts.append(f"<channel><label>{label}</label>{unit_xml}</channel>")
    parts.append("</channels></desc></info>")
    return "".join(parts)


def test_pupillometry_blink_interpolation_exclusion_and_honest_profiles() -> None:
    """Short blinks interpolate, long/boundary blinks drop, and profiles reflect actual readers."""
    by_id = {p.profile_id: p for p in OCULAR_DEVICE_PROFILES}
    assert set(by_id) == {
        "pupil_labs_core",
        "gazepoint_gp3_hd",
        "lsl_labelled_pupillometry",
        "tobii_pro_fusion",
        "sr_research_eyelink",
    }
    assert "pupil_labs_neon_200hz" not in by_id
    assert all(p.video_persistence == "NONE_EPHEMERAL_NUMERICAL_ONLY" for p in by_id.values())
    assert by_id["pupil_labs_core"].qualification_status == "ADAPTER_IMPLEMENTED_UNQUALIFIED"
    assert by_id["gazepoint_gp3_hd"].qualification_status == "ADAPTER_IMPLEMENTED_UNQUALIFIED"
    assert (
        by_id["lsl_labelled_pupillometry"].qualification_status == "ADAPTER_IMPLEMENTED_UNQUALIFIED"
    )
    assert by_id["tobii_pro_fusion"].qualification_status == "NOT_INTEGRATED"
    assert by_id["sr_research_eyelink"].qualification_status == "NOT_INTEGRATED"

    # Monotonic bounded logistic dilation index: miosis < baseline (0.5) < mydriasis
    miosis = analyse_pupillometry(_uniform_samples(3.0), baseline_pupil_mm=4.0)
    baseline = analyse_pupillometry(_uniform_samples(4.0), baseline_pupil_mm=4.0)
    mydriasis = analyse_pupillometry(_uniform_samples(5.5), baseline_pupil_mm=4.0)
    assert miosis.tonic_pupil_dilation_index == pytest.approx(
        1.0 / (1.0 + math.exp(TONIC_DILATION_LOGISTIC_SLOPE_PER_MM * 1.0))
    )
    assert baseline.tonic_pupil_dilation_index == pytest.approx(0.5)
    assert mydriasis.tonic_pupil_dilation_index == pytest.approx(
        1.0 / (1.0 + math.exp(-TONIC_DILATION_LOGISTIC_SLOPE_PER_MM * 1.5))
    )

    samples = [
        PupilGazeSample(0.00, 0.0, 0.0, 0.0, 0.0),  # leading occluded -> drop
        PupilGazeSample(0.05, 1.0, 0.5, 4.0, 0.95),  # valid
        PupilGazeSample(0.10, 1.0, 0.5, 0.0, 0.1),  # short blink (dt=150 ms) -> interp
        PupilGazeSample(0.15, 1.0, 0.5, math.nan, 0.0),  # short blink -> interp
        PupilGazeSample(0.20, 1.0, 0.5, 4.6, 0.95),  # valid
        PupilGazeSample(0.25, 1.0, 0.5, 4.6, 0.95),  # valid
        PupilGazeSample(0.35, 1.0, 0.5, 0.0, 0.0),  # long blink (dt=400 ms) -> drop
        PupilGazeSample(0.45, 1.0, 0.5, 0.0, 0.0),  # long blink -> drop
        PupilGazeSample(0.55, 1.0, 0.5, 0.0, 0.0),  # long blink -> drop
        PupilGazeSample(0.65, 1.0, 0.5, 4.8, 0.95),  # valid
        PupilGazeSample(0.70, 1.0, 0.5, 5.0, 0.95),  # valid
        PupilGazeSample(0.75, 0.0, 0.0, 0.0, 0.0),  # trailing occluded -> drop
    ]
    res = analyse_pupillometry(samples, baseline_pupil_mm=4.0, max_blink_interp_ms=250.0)
    assert res.interpolated_samples == 2
    assert res.blink_dropped_samples == 5
    assert res.valid_sample_fraction == pytest.approx(5 / 12)
    assert len(res.cleaned_pupil_mm) == 7
    assert res.cleaned_pupil_mm[1] == pytest.approx(4.2, abs=1e-6)
    assert res.cleaned_pupil_mm[2] == pytest.approx(4.4, abs=1e-6)
    assert res.peak_dilation_velocity_mm_s == pytest.approx(4.0, abs=1e-6)


def test_pupillometry_validation_refusals() -> None:
    """Invalid pupillometry sequences and bounds raise ValueError."""
    valid = _uniform_samples(4.0, count=4)
    with pytest.raises(ValueError, match="At least 4"):
        analyse_pupillometry(valid[:3])
    with pytest.raises(ValueError, match="baseline_pupil_mm"):
        analyse_pupillometry(valid, baseline_pupil_mm=0.2)
    with pytest.raises(ValueError, match="min_confidence"):
        analyse_pupillometry(valid, min_confidence=0.0)
    with pytest.raises(ValueError, match="max_blink_interp_ms"):
        analyse_pupillometry(valid, max_blink_interp_ms=-1.0)

    bad_time = [
        PupilGazeSample(0.1, 0.0, 0.0, 4.0, 1.0),
        PupilGazeSample(0.1, 0.0, 0.0, 4.0, 1.0),
        PupilGazeSample(0.2, 0.0, 0.0, 4.0, 1.0),
        PupilGazeSample(0.3, 0.0, 0.0, 4.0, 1.0),
    ]
    with pytest.raises(ValueError, match="timestamps"):
        analyse_pupillometry(bad_time)

    bad_az = list(valid)
    bad_az[1] = PupilGazeSample(0.05, 95.0, 0.0, 4.0, 1.0)
    with pytest.raises(ValueError, match="gaze_azimuth_deg"):
        analyse_pupillometry(bad_az)

    bad_el = list(valid)
    bad_el[1] = PupilGazeSample(0.05, 0.0, -95.0, 4.0, 1.0)
    with pytest.raises(ValueError, match="gaze_elevation_deg"):
        analyse_pupillometry(bad_el)

    bad_conf = list(valid)
    bad_conf[1] = PupilGazeSample(0.05, 0.0, 0.0, 4.0, 1.5)
    with pytest.raises(ValueError, match="confidence"):
        analyse_pupillometry(bad_conf)

    occluded = [
        PupilGazeSample(0.00, 0.0, 0.0, 4.0, 1.0),
        PupilGazeSample(0.05, 0.0, 0.0, 0.0, 0.0),
        PupilGazeSample(0.10, 0.0, 0.0, 0.0, 0.0),
        PupilGazeSample(0.15, 0.0, 0.0, 0.0, 0.0),
    ]
    with pytest.raises(ValueError, match="At least two valid"):
        analyse_pupillometry(occluded)


def test_ocular_lsl_xml_schema_mapping_units_and_refusals() -> None:
    """LSL schema mapping honours declared labels, case-sensitive UCUM units, and XML safety."""
    # 1. Exact Pupil Core 22-channel App-PupilLabs layout (explicit units and label-only)
    core_labels = (
        ["confidence", "norm_pos_x", "norm_pos_y"]
        + [f"gaze_point_3d_{a}" for a in "xyz"]
        + [f"eye_center{e}_3d_{a}" for e in "01" for a in "xyz"]
        + [f"gaze_normal{e}_{a}" for e in "01" for a in "xyz"]
        + ["diameter0_2d", "diameter1_2d", "diameter0_3d", "diameter1_3d"]
    )
    core_units = (
        ["normalized", "normalized", "normalized"]
        + ["mm"] * 9
        + ["normalized"] * 6
        + ["pixels", "pixels", "mm", "mm"]
    )
    core_map = resolve_ocular_lsl_channel_map(
        _make_lsl_xml(list(zip(core_labels, core_units, strict=True))), len(core_labels)
    )
    assert core_map.pupil_channels == ((20, 1.0), (21, 1.0))
    assert core_map.confidence_index == 0
    assert core_map.gaze_mode == "gaze_point_3d"
    assert core_map.gaze_3d_indices == (3, 4, 5)

    # Verify label-only Pupil Core XML (unit elements omitted on diameter0_3d/diameter1_3d)
    core_label_only = resolve_ocular_lsl_channel_map(
        _make_lsl_xml([(lab, None) for lab in core_labels]), len(core_labels)
    )
    assert core_label_only.pupil_channels == ((20, 1.0), (21, 1.0))

    # Exercise _row_to_sample on valid 3D gaze, invalid z<=0, and non-finite confidence
    core_row = [
        0.95,
        0.5,
        0.5,
        35.0,
        -3.0,
        500.0,
        20.0,
        10.0,
        25.0,
        -30.0,
        10.0,
        25.0,
        0.1,
        0.0,
        0.99,
        -0.1,
        0.0,
        0.99,
        30.0,
        31.0,
        4.5,
        4.6,
    ]
    sample_3d = _row_to_sample(core_row, 0.1, core_map)
    assert sample_3d.pupil_diameter_mm == pytest.approx(4.55)
    assert sample_3d.gaze_azimuth_deg == pytest.approx(math.degrees(math.atan2(35.0, 500.0)))
    assert sample_3d.gaze_elevation_deg == pytest.approx(
        math.degrees(math.atan2(-3.0, math.hypot(35.0, 500.0)))
    )
    assert sample_3d.confidence == pytest.approx(0.95)

    bad_z_row = list(core_row)
    bad_z_row[5] = 0.0
    bad_z_row[20] = 0.0
    bad_z_row[21] = math.nan
    bad_z_row[0] = math.nan
    sample_bad = _row_to_sample(bad_z_row, 0.2, core_map)
    assert sample_bad.pupil_diameter_mm == 0.0
    assert sample_bad.confidence == 0.0
    assert sample_bad.gaze_azimuth_deg == 0.0

    # 2. Angular units (rad + words) & SI-metre / micrometre / word length conversions
    ang_map = resolve_ocular_lsl_channel_map(
        _make_lsl_xml(
            [
                ("azimuth", "rad"),
                ("elevation", "degrees"),
                ("pupil_left", "m"),
                ("pupil_right", "millimetres"),
                ("confidence", "1"),
            ]
        ),
        5,
    )
    assert ang_map.gaze_mode == "angular"
    assert ang_map.pupil_channels == ((2, 1000.0), (3, 1.0))
    ang_ok = _row_to_sample([math.radians(10.0), -5.0, 0.0040, 4.4, 0.9], 0.0, ang_map)
    assert ang_ok.gaze_azimuth_deg == pytest.approx(10.0)
    assert ang_ok.gaze_elevation_deg == pytest.approx(-5.0)
    assert ang_ok.pupil_diameter_mm == pytest.approx(4.2)
    ang_nan = _row_to_sample([math.nan, 0.0, 0.0040, 4.4, 0.9], 0.05, ang_map)
    assert ang_nan.confidence == 0.0

    # 3. Default gaze_azimuth_deg/gaze_elevation_deg without unit & pure pupil-only mode "none"
    deg_default = resolve_ocular_lsl_channel_map(
        _make_lsl_xml(
            [
                ("gaze_azimuth_deg", None),
                ("gaze_elevation_deg", None),
                ("pupil_diameter_mm", "µm"),
                ("confidence", None),
            ]
        ),
        4,
    )
    assert deg_default.gaze_mode == "angular"
    assert deg_default.pupil_channels == ((2, 0.001),)

    none_gaze = resolve_ocular_lsl_channel_map(
        _make_lsl_xml([("pupil_diameter_mm", "mm"), ("confidence", "unitless")]), 2
    )
    assert none_gaze.gaze_mode == "none"
    none_sample = _row_to_sample([4.3, 0.99], 0.0, none_gaze)
    assert none_sample.gaze_azimuth_deg == 0.0
    assert none_sample.pupil_diameter_mm == pytest.approx(4.3)

    # 4. Refusals: Neon 2-ch pixels, 2D-only pixels, wrong-case UCUM, missing labels/units, XXE
    with pytest.raises(OcularLslSchemaError, match="no physical millimetre pupil-diameter"):
        resolve_ocular_lsl_channel_map(_make_lsl_xml([("x", "pixels"), ("y", "pixels")]), 2)
    with pytest.raises(OcularLslSchemaError, match="no physical millimetre pupil-diameter"):
        resolve_ocular_lsl_channel_map(
            _make_lsl_xml([("diameter0_2d", "pixels"), ("confidence", "1")]), 2
        )
    with pytest.raises(OcularLslSchemaError, match="unsupported length unit 'MM'"):
        resolve_ocular_lsl_channel_map(
            _make_lsl_xml([("diameter0_3d", "MM"), ("confidence", "1")]), 2
        )
    with pytest.raises(OcularLslSchemaError, match="unsupported length unit 'pixels'"):
        resolve_ocular_lsl_channel_map(
            _make_lsl_xml([("pupil_left", "pixels"), ("confidence", "1")]), 2
        )
    with pytest.raises(OcularLslSchemaError, match="explicit SI/UCUM length <unit>"):
        resolve_ocular_lsl_channel_map(
            _make_lsl_xml([("pupil_left", None), ("confidence", "1")]), 2
        )
    with pytest.raises(OcularLslSchemaError, match="confidence channel declares incompatible"):
        resolve_ocular_lsl_channel_map(
            _make_lsl_xml([("pupil_diameter_mm", "mm"), ("confidence", "mm")]), 2
        )
    with pytest.raises(OcularLslSchemaError, match="must declare a 'confidence' channel"):
        resolve_ocular_lsl_channel_map(_make_lsl_xml([("pupil_diameter_mm", "mm")]), 1)
    with pytest.raises(OcularLslSchemaError, match="unsupported angular unit 'DEG'"):
        resolve_ocular_lsl_channel_map(
            _make_lsl_xml(
                [
                    ("gaze_azimuth_deg", "DEG"),
                    ("gaze_elevation_deg", "deg"),
                    ("pupil_diameter_mm", "mm"),
                    ("confidence", "1"),
                ]
            ),
            4,
        )
    with pytest.raises(OcularLslSchemaError, match="'azimuth' channel must declare"):
        resolve_ocular_lsl_channel_map(
            _make_lsl_xml(
                [
                    ("azimuth", None),
                    ("elevation", "deg"),
                    ("pupil_diameter_mm", "mm"),
                    ("confidence", "1"),
                ]
            ),
            4,
        )
    with pytest.raises(OcularLslSchemaError, match="'elevation' channel must declare"):
        resolve_ocular_lsl_channel_map(
            _make_lsl_xml(
                [
                    ("azimuth", "deg"),
                    ("elevation", None),
                    ("pupil_diameter_mm", "mm"),
                    ("confidence", "1"),
                ]
            ),
            4,
        )
    with pytest.raises(OcularLslSchemaError, match="share identical length units"):
        resolve_ocular_lsl_channel_map(
            _make_lsl_xml(
                [
                    ("gaze_point_3d_x", "mm"),
                    ("gaze_point_3d_y", "m"),
                    ("gaze_point_3d_z", "mm"),
                    ("diameter0_3d", "mm"),
                    ("confidence", "1"),
                ]
            ),
            5,
        )
    with pytest.raises(OcularLslSchemaError, match="channel_count must be at least 1"):
        resolve_ocular_lsl_channel_map("<info />", 0)
    with pytest.raises(OcularLslSchemaError, match="positional layouts are refused"):
        resolve_ocular_lsl_channel_map("<info><desc /></info>", 4)
    with pytest.raises(OcularLslSchemaError, match="does not match stream channel_count"):
        resolve_ocular_lsl_channel_map(_make_lsl_xml([("pupil_diameter_mm", "mm")]), 2)
    with pytest.raises(OcularLslSchemaError, match="missing a non-empty <label>"):
        resolve_ocular_lsl_channel_map(_make_lsl_xml([("", "mm"), ("confidence", "1")]), 2)
    with pytest.raises(OcularLslSchemaError, match="DTD or ENTITY"):
        resolve_ocular_lsl_channel_map("<!DOCTYPE info><info />", 1)
    with pytest.raises(OcularLslSchemaError, match="Malformed ocular LSL XML"):
        resolve_ocular_lsl_channel_map("<info><desc>", 1)
    with pytest.raises(OcularLslSchemaError, match="exceeds"):
        resolve_ocular_lsl_channel_map("<info>" + ("a" * MAX_OCULAR_LSL_XML_BYTES) + "</info>", 1)
    deep_xml = "<a>" * (MAX_OCULAR_LSL_XML_DEPTH + 1) + "</a>" * (MAX_OCULAR_LSL_XML_DEPTH + 1)
    with pytest.raises(OcularLslSchemaError, match="depth or node limits"):
        resolve_ocular_lsl_channel_map(deep_xml, 1)
    wide_xml = "<info>" + ("<x/>" * (MAX_OCULAR_LSL_XML_NODES + 1)) + "</info>"
    with pytest.raises(OcularLslSchemaError, match="depth or node limits"):
        resolve_ocular_lsl_channel_map(wide_xml, 1)


def test_gazepoint_v2_vendor_vectors_visual_angle_and_host_validation() -> None:
    """Open Gaze API v2.0 §5.8–§5.11 vendor vectors, exact atan2 visual angle, and SSRF guard."""
    # Exact verbatim Open Gaze API v2.0 §5.10 and §5.11 worked examples
    v2_left_example = (
        '<REC LEYEX="-0.04796" LEYEY="0.00305" LEYEZ="0.69235" LPUPILD="0.00210" LPUPILV="1" />'
    )
    v2_right_example = (
        '<REC REYEX="0.04321" REYEY="0.00213" REYEZ="0.66543" RPUPILD="0.00240" RPUPILV="1" />'
    )
    left_only, right_none = parse_gazepoint_eye_3d_pupil_mm(v2_left_example)
    assert left_only == pytest.approx(2.10)
    assert right_none is None
    left_none, right_only = parse_gazepoint_eye_3d_pupil_mm(v2_right_example)
    assert left_none is None
    assert right_only == pytest.approx(2.40)
    assert parse_gazepoint_eye_3d_pupil_mm(
        '<REC LPUPILD="0.00210" LPUPILV="0" RPUPILD="0.00240" RPUPILV="0" />'
    ) == (None, None)
    with pytest.raises(ValueError, match="LPUPILD/LPUPILV"):
        parse_gazepoint_eye_3d_pupil_mm('<REC TIME="1.0" />')

    # Combined API v2.0 §5.3 + §5.8 + §5.9 + §5.10 + §5.11 record
    combined_vendor = (
        '<REC TIME="4.99716" FPOGX="0.60000" FPOGY="0.40000" FPOGV="1" '
        'LPCX="0.40525" LPCY="0.32822" LPD="15.23866" LPS="1.04834" LPV="1" '
        'RPCX="0.79375" RPCY="0.54131" RPD="12.69461" RPS="1.12750" RPV="1" '
        'LEYEX="-0.04796" LEYEY="0.00305" LEYEZ="0.69235" LPUPILD="0.00210" LPUPILV="1" '
        'REYEX="0.04321" REYEY="0.00213" REYEZ="0.66543" RPUPILD="0.00240" RPUPILV="1" />'
    )
    approx_s = parse_gazepoint_rec_line(combined_vendor)
    assert approx_s.timestamp_s == pytest.approx(4.99716)
    assert approx_s.gaze_azimuth_deg == pytest.approx(5.0)
    assert approx_s.gaze_elevation_deg == pytest.approx(-3.0)
    assert approx_s.pupil_diameter_mm == pytest.approx(2.25)
    assert approx_s.confidence == 1.0

    # Exact trigonometric visual angle when physical screen geometry is provided
    exact_s = parse_gazepoint_rec_line(
        combined_vendor,
        screen_width_m=0.52,
        screen_height_m=0.30,
        viewing_distance_m=0.65,
    )
    assert exact_s.gaze_azimuth_deg == pytest.approx(math.degrees(math.atan2(0.1 * 0.52, 0.65)))
    assert exact_s.gaze_elevation_deg == pytest.approx(math.degrees(math.atan2(-0.1 * 0.30, 0.65)))

    # Monocular right eye valid via LPUPILV/RPUPILV (without optional LPV/RPV)
    mono = (
        '<REC TIME="1.30" FPOGX="0.5" FPOGY="0.5" FPOGV="1" '
        'LPUPILD="0.0040" LPUPILV="0" RPUPILD="0.0038" RPUPILV="1" />'
    )
    mono_s = parse_gazepoint_rec_line(mono)
    assert mono_s.pupil_diameter_mm == pytest.approx(3.8)
    assert mono_s.confidence == 1.0

    # Optional LPV="0" invalidates left eye even when LPUPILV="1"
    lpv_drop = (
        '<REC TIME="1.32" FPOGX="0.5" FPOGY="0.5" FPOGV="1" '
        'LPV="0" RPV="1" LPUPILD="0.0040" LPUPILV="1" RPUPILD="0.0036" RPUPILV="1" />'
    )
    assert parse_gazepoint_rec_line(lpv_drop).pupil_diameter_mm == pytest.approx(3.6)

    # Neither pupil valid -> confidence 0.0
    no_pupil = (
        '<REC TIME="1.35" FPOGX="0.5" FPOGY="0.5" FPOGV="1" '
        'LPUPILD="0.0" LPUPILV="0" RPUPILD="0.0" RPUPILV="0" />'
    )
    assert parse_gazepoint_rec_line(no_pupil).confidence == 0.0

    with pytest.raises(ValueError, match="maximum permitted length"):
        parse_gazepoint_rec_line("x" * (MAX_GAZEPOINT_LINE_BYTES + 1))
    with pytest.raises(ValueError, match="Field-of-view"):
        parse_gazepoint_rec_line(combined_vendor, approx_fov_horizontal_deg=0.0)
    with pytest.raises(ValueError, match="provided together"):
        parse_gazepoint_rec_line(combined_vendor, screen_width_m=0.52)
    with pytest.raises(ValueError, match="positive and finite"):
        parse_gazepoint_rec_line(
            combined_vendor, screen_width_m=0.52, screen_height_m=0.30, viewing_distance_m=0.0
        )
    with pytest.raises(ValueError, match="<REC"):
        parse_gazepoint_rec_line('<ACK ID="ENABLE_SEND_DATA" STATE="1" />')
    with pytest.raises(ValueError, match="missing required"):
        parse_gazepoint_rec_line('<REC FPOGX="0.5" />')
    with pytest.raises(ValueError, match="numeric"):
        parse_gazepoint_rec_line('<REC TIME="bad" />')
    with pytest.raises(ValueError, match="finite"):
        parse_gazepoint_rec_line('<REC TIME="nan" />')
    with pytest.raises(ValueError, match="non-negative"):
        parse_gazepoint_rec_line(
            '<REC TIME="-1.0" FPOGX="0.5" FPOGY="0.5" FPOGV="1" '
            'LPUPILD="0.004" LPUPILV="1" RPUPILD="0.004" RPUPILV="1" />'
        )

    assert validate_local_gazepoint_host("localhost") == "localhost"
    assert validate_local_gazepoint_host("127.0.0.1") == "127.0.0.1"
    assert validate_local_gazepoint_host("192.168.1.42") == "192.168.1.42"
    assert validate_local_gazepoint_host("::1") == "::1"
    for bad_host in ("", "example.com", "8.8.8.8", "169.254.169.254", "0.0.0.0"):
        with pytest.raises(ValueError):
            validate_local_gazepoint_host(bad_host)


def test_gazepoint_refuses_a_pupil_that_is_finite_only_in_metres() -> None:
    """A diameter too large for millimetres is refused, and the mean of two huge ones is finite."""

    def record(left: str, right: str) -> str:
        return (
            '<REC TIME="1" FPOGX="0.5" FPOGY="0.5" FPOGV="1" '
            f'LPUPILD="{left}" LPUPILV="1" RPUPILD="{right}" RPUPILV="1" />'
        )

    for left, right, key in (("1e306", "0.003", "LPUPILD"), ("0.003", "1e306", "RPUPILD")):
        for decode in (parse_gazepoint_eye_3d_pupil_mm, parse_gazepoint_rec_line):
            with pytest.raises(ValueError, match=f"'{key}' must be finite"):
                decode(record(left, right))
    huge = parse_gazepoint_rec_line(record("1.7e305", "1.7e305"))
    assert huge.pupil_diameter_mm == 1.7e305 * 1000


def test_gazepoint_enable_enforcing_loopback_tcp_and_production_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Spec-faithful loopback TCP server emits ONLY fields matching received API v2.0 enables."""
    mode = {"behavior": "normal"}
    received_enables: list[set[str]] = []

    class _SpecFaithfulGazepointHandler(socketserver.StreamRequestHandler):
        def handle(self) -> None:
            enabled: set[str] = set()
            while True:
                raw = self.rfile.readline(1024)
                if not raw:
                    break
                text = raw.decode("ascii", errors="replace").strip()
                m = _SET_CMD_RE.match(text)
                if m is not None:
                    cmd_id = m.group(1)
                    enabled.add(cmd_id)
                    if cmd_id == "ENABLE_SEND_DATA":
                        break
            received_enables.append(enabled)

            behavior = mode["behavior"]
            with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                if behavior == "oversize":
                    pad = b'<ACK ID="PAD" STATE="1" />\r\n' * 12000
                    assert len(pad) > MAX_GAZEPOINT_READ_BYTES
                    self.wfile.write(pad)
                    self.wfile.flush()
                    return
                self.wfile.write(b'<ACK ID="ENABLE_SEND_DATA" STATE="1" />\r\n\r\n')
                count = 2 if behavior == "short" else 6
                for idx in range(count):
                    fields: list[str] = []
                    if "ENABLE_SEND_TIME" in enabled:
                        fields.append(f'TIME="{idx * 0.05:.3f}"')
                    if "ENABLE_SEND_POG_FIX" in enabled:
                        fields.append('FPOGX="0.5" FPOGY="0.5" FPOGV="1"')
                    if "ENABLE_SEND_PUPIL_LEFT" in enabled:
                        fields.append('LPCX="0.4" LPCY="0.3" LPD="15.0" LPS="1.0" LPV="1"')
                    if "ENABLE_SEND_PUPIL_RIGHT" in enabled:
                        fields.append('RPCX="0.7" RPCY="0.5" RPD="14.0" RPS="1.0" RPV="1"')
                    if "ENABLE_SEND_EYE_LEFT" in enabled:
                        fields.append(
                            'LEYEX="-0.04" LEYEY="0.00" LEYEZ="0.68" LPUPILD="0.0044" LPUPILV="1"'
                        )
                    if "ENABLE_SEND_EYE_RIGHT" in enabled:
                        fields.append(
                            'REYEX="0.04" REYEY="0.00" REYEZ="0.68" RPUPILD="0.0046" RPUPILV="1"'
                        )
                    self.wfile.write(f"<REC {' '.join(fields)} />\r\n".encode("ascii"))
                self.wfile.flush()

    class _ReuseTCPServer(socketserver.ThreadingTCPServer):
        allow_reuse_address = True

    server = _ReuseTCPServer(("127.0.0.1", 0), _SpecFaithfulGazepointHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        monkeypatch.delenv("FLUCTARA_PRODUCTION", raising=False)

        assert b"ENABLE_SEND_PUPILMM" not in GAZEPOINT_ENABLE_COMMANDS
        assert b"ENABLE_SEND_BLINK" not in GAZEPOINT_ENABLE_COMMANDS
        samples = read_local_gazepoint_tcp_samples(
            "127.0.0.1", port, sample_count=6, timeout_s=60.0
        )
        assert len(samples) == 6
        assert received_enables[-1] == {
            "ENABLE_SEND_TIME",
            "ENABLE_SEND_POG_FIX",
            "ENABLE_SEND_PUPIL_LEFT",
            "ENABLE_SEND_PUPIL_RIGHT",
            "ENABLE_SEND_EYE_LEFT",
            "ENABLE_SEND_EYE_RIGHT",
            "ENABLE_SEND_DATA",
        }
        summary = analyse_pupillometry(samples, baseline_pupil_mm=4.0)
        assert summary.mean_pupil_mm == pytest.approx(4.5, abs=1e-6)
        assert summary.tonic_pupil_dilation_index > 0.5

        # Negative check: non-v2.0 enables (missing EYE_LEFT/EYE_RIGHT) are refused by parser
        chunks: list[bytes] = []
        with socket.create_connection(("127.0.0.1", port), timeout=120) as raw_sock:
            raw_sock.sendall(
                b'<SET ID="ENABLE_SEND_TIME" STATE="1" />\r\n'
                b'<SET ID="ENABLE_SEND_POG_FIX" STATE="1" />\r\n'
                b'<SET ID="ENABLE_SEND_DATA" STATE="1" />\r\n'
            )
            while chunk := raw_sock.recv(4096):
                chunks.append(chunk)
        data = b"".join(chunks).decode("ascii")
        rec_lines = [ln.strip() for ln in data.splitlines() if ln.strip().startswith("<REC")]
        assert rec_lines
        with pytest.raises(ValueError, match="LPUPILD"):
            parse_gazepoint_rec_line(rec_lines[0])

        mode["behavior"] = "short"
        with pytest.raises(ValueError, match="closed before delivering"):
            read_local_gazepoint_tcp_samples("127.0.0.1", port, sample_count=6, timeout_s=60.0)

        mode["behavior"] = "oversize"
        with pytest.raises(ValueError, match="256 KiB"):
            read_local_gazepoint_tcp_samples("127.0.0.1", port, sample_count=6, timeout_s=60.0)

        with pytest.raises(ValueError, match="port"):
            read_local_gazepoint_tcp_samples("127.0.0.1", 0)
        with pytest.raises(ValueError, match="sample_count"):
            read_local_gazepoint_tcp_samples("127.0.0.1", port, sample_count=0)
        with pytest.raises(ValueError, match="timeout_s"):
            read_local_gazepoint_tcp_samples("127.0.0.1", port, timeout_s=0.0)

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            unused_port = sock.getsockname()[1]
        with pytest.raises(ValueError, match="Failed to read local Gazepoint TCP endpoint"):
            read_local_gazepoint_tcp_samples("127.0.0.1", unused_port, timeout_s=0.5)

        monkeypatch.setenv("FLUCTARA_PRODUCTION", "1")
        with pytest.raises(LocalHardwareRuntimeRequiredError):
            read_local_gazepoint_tcp_samples("127.0.0.1", port)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=120)


def test_eog_blink_saccade_activity_extraction_and_validation() -> None:
    """Periocular EOG detects blinks, masks ±200 ms blink flanks, and scores active bin fraction."""
    fs_hz = 200.0
    n = int(10.0 * fs_hz)
    t = np.arange(n, dtype=np.float64) / fs_hz

    # 3 wide spontaneous blinks (~320 ms span, 220 uV peak, sigma=55 ms) at 1.0, 4.0, 7.0 s
    veog = np.zeros(n, dtype=np.float64)
    for t_b in (1.0, 4.0, 7.0):
        veog += 220.0 * np.exp(-0.5 * ((t - t_b) / 0.055) ** 2)

    heog = np.zeros(n, dtype=np.float64)
    # 4 rapid horizontal saccade steps well outside ±200 ms blink windows
    for idx, t_s in enumerate((2.2, 3.3, 5.5, 8.4)):
        sign = 1.0 if idx % 2 == 0 else -1.0
        heog += sign * 60.0 / (1.0 + np.exp(np.clip(-(t - t_s) / 0.008, -60.0, 60.0)))

    dual = extract_eog_events(veog.tolist(), heog.tolist(), sampling_rate_hz=fs_hz)
    assert dual.blink_count == 3
    assert dual.blink_rate_per_min == pytest.approx(18.0, abs=0.5)
    assert dual.saccade_count == 4
    assert dual.saccade_active_bin_fraction == pytest.approx(0.4, abs=0.05)

    # Default ±200 ms mask suppresses full flanks of wide 320 ms blinks on single-channel VEOG
    veog_only = extract_eog_events(veog.tolist(), None, sampling_rate_hz=fs_hz)
    assert veog_only.blink_count == 3
    assert veog_only.saccade_count == 0
    assert veog_only.saccade_active_bin_fraction == 0.0

    # Validation refusals
    with pytest.raises(ValueError, match="at least 8"):
        extract_eog_events([0.0] * 7, sampling_rate_hz=200.0)
    with pytest.raises(ValueError, match="sampling_rate_hz"):
        extract_eog_events([0.0] * 16, sampling_rate_hz=0.0)
    with pytest.raises(ValueError, match="blink_threshold_uv"):
        extract_eog_events([0.0] * 16, sampling_rate_hz=200.0, blink_threshold_uv=0.0)
    with pytest.raises(ValueError, match="saccade_velocity_uv_s"):
        extract_eog_events([0.0] * 16, sampling_rate_hz=200.0, saccade_velocity_uv_s=-1.0)
    with pytest.raises(ValueError, match="blink_mask_half_window_s"):
        extract_eog_events([0.0] * 16, sampling_rate_hz=200.0, blink_mask_half_window_s=0.0)
    with pytest.raises(ValueError, match="veog_uv samples must be finite"):
        extract_eog_events([math.nan] + [0.0] * 15, sampling_rate_hz=200.0)
    with pytest.raises(ValueError, match="match veog_uv length"):
        extract_eog_events([0.0] * 16, [0.0] * 12, sampling_rate_hz=200.0)
    with pytest.raises(ValueError, match="heog_uv samples must be finite"):
        extract_eog_events([0.0] * 16, [math.inf] + [0.0] * 15, sampling_rate_hz=200.0)
