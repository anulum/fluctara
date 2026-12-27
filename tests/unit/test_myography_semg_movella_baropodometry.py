# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Unit Tests for Myography, Movella DOT IMU & Plantar Baropodometry
"""Real-surface unit tests for surface sEMG, Movella DOT IMU, and baropodometry CoP."""

from __future__ import annotations

import json
import math
import struct
import subprocess
import sys

import numpy as np
import pytest

from fluctara.api.v1 import protocol_packages_myography as myo_router_mod
from fluctara.devices.myography import (
    BAROPODOMETRY_DEVICE_PROFILES,
    DEFAULT_JAW_CLENCH_RMS_UV,
    MAX_SEMG_RATE_HZ,
    MIN_SEMG_RATE_HZ,
    MOVELLA_DOT_PROFILE,
    SEMG_DEVICE_PROFILES,
    analyse_baropodometry,
    analyse_semg,
    parse_movella_dot_payload,
)


def test_semg_rms_mdf_mnf_fatigue_shift_and_advisory_jaw_clench_flag() -> None:
    """sEMG recovers RMS and MDF/MNF fatigue shifts and flags broadband jaw clenches only."""
    assert len(SEMG_DEVICE_PROFILES) == 5
    assert all(p.qualification_status == "NOT_INTEGRATED" for p in SEMG_DEVICE_PROFILES)
    assert myo_router_mod.MIN_SEMG_RATE_HZ == MIN_SEMG_RATE_HZ
    assert myo_router_mod.MAX_SEMG_RATE_HZ == MAX_SEMG_RATE_HZ
    assert myo_router_mod.DEFAULT_JAW_CLENCH_RMS_UV == DEFAULT_JAW_CLENCH_RMS_UV

    fs_hz = 1000.0
    t = np.arange(1000, dtype=np.float64) / fs_hz

    # Fresh broadband masseter clench (120 Hz dominant, amplitude 100 uV -> RMS ~70.7 uV)
    clench = 100.0 * np.sin(2.0 * math.pi * 120.0 * t)
    fresh = analyse_semg(clench.tolist(), sampling_rate_hz=fs_hz)
    assert fresh.rms_uv == pytest.approx(100.0 / math.sqrt(2.0), abs=0.5)
    assert fresh.median_frequency_hz == pytest.approx(120.0, abs=2.0)
    assert fresh.mean_frequency_hz == pytest.approx(120.0, abs=2.0)
    assert fresh.jaw_clench_veto is True
    assert fresh.veto_reason == "masseter_temporalis_jaw_clench_detected"
    assert fresh.high_freq_power_ratio > 0.90
    assert len(fresh.envelope_rms_uv) == 20

    # Fatigued lower-frequency muscle tone (70 Hz dominant, resting amplitude 20 uV -> no veto)
    fatigued = analyse_semg(
        (20.0 * np.sin(2.0 * math.pi * 70.0 * t)).tolist(), sampling_rate_hz=fs_hz
    )
    assert fatigued.median_frequency_hz < fresh.median_frequency_hz - 40.0
    assert fatigued.jaw_clench_veto is False
    assert fatigued.veto_reason == "no_myogenic_clench_veto"

    # Large slow 3 Hz baseline drift (RMS 70 uV, low HF ratio) must NOT trigger EMG clench veto
    drift = analyse_semg((100.0 * np.sin(2.0 * math.pi * 3.0 * t)).tolist(), sampling_rate_hz=fs_hz)
    assert drift.rms_uv > 65.0
    assert drift.high_freq_power_ratio < 0.05
    assert drift.jaw_clench_veto is False


def test_semg_validation_refusals() -> None:
    """Malformed sEMG waveforms and parameters raise ValueError."""
    sig = np.sin(np.linspace(0.0, 20.0, 128)).tolist()
    with pytest.raises(ValueError, match="at least 64"):
        analyse_semg(sig[:63], sampling_rate_hz=1000.0)
    with pytest.raises(ValueError, match="sampling_rate_hz"):
        analyse_semg(sig, sampling_rate_hz=250.0)
    with pytest.raises(ValueError, match="sampling_rate_hz"):
        analyse_semg(sig, sampling_rate_hz=5000.0)
    with pytest.raises(ValueError, match="window_ms"):
        analyse_semg(sig, sampling_rate_hz=1000.0, window_ms=0.0)
    with pytest.raises(ValueError, match="jaw_clench_rms_threshold_uv"):
        analyse_semg(sig, sampling_rate_hz=1000.0, jaw_clench_rms_threshold_uv=-1.0)
    with pytest.raises(ValueError, match="finite"):
        analyse_semg([math.nan] + sig[1:], sampling_rate_hz=1000.0)
    with pytest.raises(ValueError, match="non-zero variance"):
        analyse_semg([5.0] * 128, sampling_rate_hz=1000.0)


def test_movella_dot_payload_decoding_and_validation() -> None:
    """Movella DOT BLE Complete Quaternion payload decodes unit quaternions and Euler angles."""
    assert MOVELLA_DOT_PROFILE.qualification_status == "ADAPTER_IMPLEMENTED_UNQUALIFIED"

    # 90 deg yaw about Z axis: q = (cos 45 deg, 0, 0, sin 45 deg)
    c45 = math.cos(math.radians(45.0))
    s45 = math.sin(math.radians(45.0))
    payload = struct.pack("<Ifffffff", 123_456, c45, 0.0, 0.0, s45, 0.1, -0.2, 0.3)
    sample = parse_movella_dot_payload(payload)
    assert sample.timestamp_us == 123_456
    assert sample.yaw_deg == pytest.approx(90.0, abs=1e-3)
    assert sample.roll_deg == pytest.approx(0.0, abs=1e-3)
    assert sample.pitch_deg == pytest.approx(0.0, abs=1e-3)
    assert sample.free_accel_m_s2 == pytest.approx((0.1, -0.2, 0.3), abs=1e-5)

    # Trailing status bytes up to 40 bytes accepted
    padded = payload + b"\x00" * 8
    assert parse_movella_dot_payload(padded).yaw_deg == pytest.approx(90.0, abs=1e-3)

    # Validation refusals
    with pytest.raises(ValueError, match="32 to 40 bytes"):
        parse_movella_dot_payload(b"\x00" * 31)
    with pytest.raises(ValueError, match="32 to 40 bytes"):
        parse_movella_dot_payload(b"\x00" * 41)
    bad_nan = struct.pack("<Ifffffff", 1, math.nan, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    with pytest.raises(ValueError, match="non-finite"):
        parse_movella_dot_payload(bad_nan)
    bad_norm = struct.pack("<Ifffffff", 1, 0.1, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    with pytest.raises(ValueError, match="quaternion norm"):
        parse_movella_dot_payload(bad_norm)


def test_baropodometry_cop_sway_and_95_ellipse() -> None:
    """Plantar baropodometry recovers exact CoP coordinates, sway velocity, and 95 % ellipse."""
    assert len(BAROPODOMETRY_DEVICE_PROFILES) == 2
    assert all(p.qualification_status == "NOT_INTEGRATED" for p in BAROPODOMETRY_DEVICE_PROFILES)

    # 4 corner insole sensors at (+-50 mm ML, +-100 mm AP)
    coords = [(-50.0, -100.0), (50.0, -100.0), (50.0, 100.0), (-50.0, 100.0)]
    # 16 loaded frames tracing a 20 mm radius circle at 10 Hz plus 1 unloaded swing frame
    angles = np.linspace(0.0, 2.0 * math.pi, 16, endpoint=False)
    frames: list[list[float]] = [[0.0, 0.0, 0.0, 0.0]]  # unloaded frame (< 10 N) skipped
    for theta in angles:
        # Target CoP (x, y) in mm via bilinear corner weights on [-50, 50] x [-100, 100]
        cx = 20.0 * math.cos(float(theta))
        cy = 20.0 * math.sin(float(theta))
        u = (cx + 50.0) / 100.0
        v = (cy + 100.0) / 200.0
        total_f = 500.0
        frames.append(
            [
                total_f * (1.0 - u) * (1.0 - v),
                total_f * u * (1.0 - v),
                total_f * u * v,
                total_f * (1.0 - u) * v,
            ]
        )

    res = analyse_baropodometry(coords, frames, sampling_rate_hz=10.0)
    assert len(res.cop_ml_mm) == 16
    assert res.mean_cop_ml_mm == pytest.approx(0.0, abs=1e-6)
    assert res.mean_cop_ap_mm == pytest.approx(0.0, abs=1e-6)
    assert res.peak_total_force_n == pytest.approx(500.0)
    assert res.sway_path_length_mm > 100.0
    assert res.mean_sway_velocity_mm_s == pytest.approx(res.sway_path_length_mm / 1.5, abs=1e-6)

    # For N=16 points uniformly on radius R=20 mm: var(x) = var(y) = R^2 / 2 * (N/(N-1))
    expected_var = (20.0**2 / 2.0) * (16.0 / 15.0)
    expected_area = math.pi * (-2.0 * math.log(0.05)) * expected_var
    assert res.confidence_ellipse_area_mm2 == pytest.approx(expected_area, rel=1e-6)

    # Validation refusals
    with pytest.raises(ValueError, match="At least 3"):
        analyse_baropodometry(coords[:2], frames, sampling_rate_hz=10.0)
    with pytest.raises(ValueError, match="At least 4 plantar force"):
        analyse_baropodometry(coords, frames[:3], sampling_rate_hz=10.0)
    with pytest.raises(ValueError, match="sampling_rate_hz"):
        analyse_baropodometry(coords, frames, sampling_rate_hz=0.0)
    with pytest.raises(ValueError, match="min_total_force_n"):
        analyse_baropodometry(coords, frames, sampling_rate_hz=10.0, min_total_force_n=0.0)
    with pytest.raises(ValueError, match="finite \\(ml_mm, ap_mm\\)"):
        analyse_baropodometry(
            [(math.nan, 0.0), (1.0, 0.0), (0.0, 1.0)], frames, sampling_rate_hz=10.0
        )
    with pytest.raises(ValueError, match="match the sensor coordinate count"):
        analyse_baropodometry(coords, [[10.0, 10.0]] * 4, sampling_rate_hz=10.0)
    with pytest.raises(ValueError, match="non-negative"):
        analyse_baropodometry(coords, [[-1.0, 10.0, 10.0, 10.0]] * 4, sampling_rate_hz=10.0)
    with pytest.raises(ValueError, match="At least 4 loaded"):
        analyse_baropodometry(coords, [[0.0, 0.0, 0.0, 0.0]] * 4, sampling_rate_hz=10.0)


def test_myography_router_defers_device_and_scipy_imports() -> None:
    """Importing the myography router never eagerly loads fluctara.devices or SciPy."""
    script = (
        "import json, sys; "
        "import fluctara.api.v1.protocol_packages_myography as rmod; "
        "watched = ('fluctara.devices', 'scipy', 'pylsl', 'brainflow'); "
        "before = {k: any(m == k or m.startswith(k + '.') for m in sys.modules) for k in watched}; "
        "res = rmod.myography_profiles(); "
        "after = 'fluctara.devices.myography.movella_dot' in sys.modules; "
        "print(json.dumps({'before': before, 'after': after, "
        "'semg_count': len(res['semg_profiles'])}))"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout.strip())
    assert data["before"] == {
        "fluctara.devices": False,
        "scipy": False,
        "pylsl": False,
        "brainflow": False,
    }
    assert data["after"] is True
    assert data["semg_count"] == 5
