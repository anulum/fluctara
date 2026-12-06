# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Real CLI Calibrate Rate-Window Integration Tests
"""Verify ``fluctara calibrate`` honours per-rate FFT windows and fails closed on invalid input."""

from __future__ import annotations

import math
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from fluctara.biometrics.processing import band_power_window
from fluctara.cli import main

_BAND_LINE = re.compile(r"^\s*(alpha|beta|delta|gamma|smr|theta):\s*([0-9.]+)\s*$")
_EXPECTED_BANDS = {"alpha", "beta", "delta", "gamma", "smr", "theta"}


def _parse_band_powers(stdout: str) -> dict[str, float]:
    powers: dict[str, float] = {}
    for line in stdout.splitlines():
        match = _BAND_LINE.match(line)
        if match is not None:
            powers[match.group(1)] = float(match.group(2))
    return powers


@pytest.mark.parametrize(
    ("rate", "duration", "expected_window", "expected_count"),
    [
        (64.0, 2.0, 64, 2),
        (250.0, 3.0, 256, 2),
        (256.0, 3.0, 256, 3),
        (256.0, 1.5, 256, 1),
        (500.0, 3.0, 512, 2),
        (1000.0, 3.0, 1024, 2),
    ],
)
def test_calibrate_main_succeeds_across_rates_and_partial_tails(
    capsys: pytest.CaptureFixture[str],
    rate: float,
    duration: float,
    expected_window: int,
    expected_count: int,
) -> None:
    """``calibrate`` sizes the analyser and chunks to band_power_window and drops partial tails."""
    assert band_power_window(rate) == expected_window
    rc = main(["calibrate", "--duration", str(duration), "--sample-rate", str(rate)])
    captured = capsys.readouterr()

    assert rc == 0, captured.err
    assert captured.err == ""
    assert f"{expected_window}-sample windows" in captured.out
    assert f"({expected_count} windows)" in captured.out

    powers = _parse_band_powers(captured.out)
    assert set(powers) == _EXPECTED_BANDS
    for band, value in powers.items():
        assert math.isfinite(value), f"{band} non-finite at {rate} Hz"
        assert value > 0.0, f"{band} must be > 0 at {rate} Hz with {expected_window}-sample FFT"


@pytest.mark.parametrize("rate", [250, 256, 500, 1000])
def test_calibrate_real_subprocess_across_required_rates(rate: int) -> None:
    """Invoking ``python -m fluctara.cli calibrate`` succeeds cleanly at 250, 256, 500, 1000 Hz."""
    repo_src = str(Path(__file__).resolve().parents[2] / "src")
    env = dict(os.environ)
    existing_py = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{repo_src}:{existing_py}" if existing_py else repo_src

    res = subprocess.run(
        [
            sys.executable,
            "-m",
            "fluctara.cli",
            "calibrate",
            "--duration",
            "3",
            "--sample-rate",
            str(rate),
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    expected_window = band_power_window(float(rate))
    expected_count = int(3 * rate) // expected_window

    assert res.returncode == 0, res.stderr
    assert f"{expected_window}-sample windows" in res.stdout
    assert f"({expected_count} windows)" in res.stdout

    powers = _parse_band_powers(res.stdout)
    assert set(powers) == _EXPECTED_BANDS
    assert all(math.isfinite(v) and v > 0.0 for v in powers.values())


@pytest.mark.parametrize("bad_rate", ["0", "-10", "63.9", "4096.1", "nan", "inf"])
def test_calibrate_refuses_invalid_sample_rate(
    capsys: pytest.CaptureFixture[str], bad_rate: str
) -> None:
    """Out-of-range or non-finite sample rates exit 1 cleanly without crashing."""
    rc = main(["calibrate", "--duration", "3", "--sample-rate", bad_rate])
    captured = capsys.readouterr()
    assert rc == 1
    assert "EEG sample rate must be a finite number from 64 to 4096 Hz" in captured.err


@pytest.mark.parametrize("bad_duration", ["0", "-1", "nan", "inf"])
def test_calibrate_refuses_invalid_duration(
    capsys: pytest.CaptureFixture[str], bad_duration: str
) -> None:
    """Zero, negative, or non-finite durations exit 1 cleanly."""
    rc = main(["calibrate", "--duration", bad_duration, "--sample-rate", "256"])
    captured = capsys.readouterr()
    assert rc == 1
    assert "calibration duration must be a finite positive number" in captured.err


@pytest.mark.parametrize(
    ("duration", "rate", "expected_window"),
    [
        ("1", "250", 256),
        ("0.5", "256", 256),
        ("1", "500", 512),
        ("1", "1000", 1024),
    ],
)
def test_calibrate_refuses_duration_shorter_than_one_window(
    capsys: pytest.CaptureFixture[str],
    duration: str,
    rate: str,
    expected_window: int,
) -> None:
    """Durations producing fewer samples than one full FFT window exit 1 cleanly."""
    rc = main(["calibrate", "--duration", duration, "--sample-rate", rate])
    captured = capsys.readouterr()
    assert rc == 1
    assert f"fewer than one {expected_window}-sample window" in captured.err
