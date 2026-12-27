# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — HRV validation and replay
"""Check reported HRV readings and replay real WFDB files with known peaks."""

from __future__ import annotations

import math
import sys
from collections.abc import Mapping
from importlib.util import find_spec
from pathlib import Path

import numpy as np
import numpy.typing as npt
import pytest

from fluctara.replay import HrvValidationReport, WfdbReader, validate_hrv
from tests.device_python import device_path_without_engine, run_device_python
from tests.unit._wfdb_fixture import write_wfdb

_HEALTHY = {
    "mean_hr_bpm": 75.0,
    "rmssd_ms": 40.0,
    "sdnn_ms": 50.0,
    "hf_power": 500.0,
    "lf_hf_ratio": 1.5,
}


def _ecg_record(path: Path, n_beats: int = 30, period: int = 150) -> Path:
    """Write a WFDB recording with a fixed distance between successive spikes."""
    signal: npt.NDArray[np.int32] = np.zeros(period * (n_beats + 1), dtype=np.int32)
    for beat in range(1, n_beats + 1):
        centre = beat * period
        signal[centre - 2 : centre + 3] = [-120, 180, 600, 180, -120]
    return write_wfdb(path, [signal], fmt=16, sample_rate=250.0)


def _report(metrics: Mapping[str, object]) -> HrvValidationReport:
    """Check a set of recorded values with fixed provenance."""
    return HrvValidationReport.from_metrics(
        metrics, source="h", signal_label="ECG0", n_beats=30, sample_rate=250.0
    )


@pytest.mark.parametrize("rate", [20.0, 75.0, 300.0])
def test_healthy_report(rate: float) -> None:
    """Both limits for mean heart rate and zero power are inclusive."""
    report = _report({**_HEALTHY, "mean_hr_bpm": rate, "hf_power": 0.0, "lf_hf_ratio": 0.0})
    assert (report.source, report.signal_label, report.n_beats, report.sample_rate) == (
        "h",
        "ECG0",
        30,
        250.0,
    )
    assert report.mean_hr_bpm == rate
    assert report.rmssd_ms == 40.0
    assert report.sdnn_ms == 50.0
    assert report.hf_power == report.lf_hf_ratio == 0.0
    assert report.all_finite is True
    assert report.within_bounds is True


@pytest.mark.parametrize(
    "override",
    [
        {"rmssd_ms": -1.0},
        {"rmssd_ms": 0.0},
        {"sdnn_ms": 0.0},
        {"hf_power": -5.0},
        {"lf_hf_ratio": -0.1},
        {"mean_hr_bpm": 500.0},
        {"mean_hr_bpm": 5.0},
    ],
)
def test_out_of_bounds_flagged(override: dict[str, float]) -> None:
    """A finite value may still lie outside the report's bounds."""
    report = _report({**_HEALTHY, **override})
    assert report.all_finite is True
    assert report.within_bounds is False


@pytest.mark.parametrize("field", list(_HEALTHY))
@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf])
def test_non_finite_flagged(field: str, value: float) -> None:
    """A non-finite reading must never pass a one-sided range check."""
    report = _report({**_HEALTHY, field: value})
    assert report.all_finite is False
    assert report.within_bounds is False


@pytest.mark.parametrize("reading", ["40.0", True, None])
def test_a_reading_that_is_not_a_number_is_refused(reading: object) -> None:
    """Report the offending key when the analyser gives a non-numeric reading."""
    with pytest.raises(ValueError, match="'rmssd_ms' is not a number"):
        _report({**_HEALTHY, "rmssd_ms": reading})


@pytest.mark.parametrize("field", list(_HEALTHY))
def test_a_missing_reading_is_refused(field: str) -> None:
    """An omitted reading must not turn into a zero."""
    with pytest.raises(KeyError, match=field):
        _report({key: value for key, value in _HEALTHY.items() if key != field})


@pytest.mark.parametrize("n", [0, 1, 2, 5, 19])
def test_too_few_beats_raises(n: int, tmp_path: Path) -> None:
    """Report the peak count only when at least one interval exists."""
    path = _ecg_record(tmp_path / "few.hea", n_beats=n)
    expected = "fewer than 2" if n < 2 else f"only {n}"
    with WfdbReader(path) as reader, pytest.raises(ValueError, match=f"{expected} beats detected"):
        validate_hrv(reader)


def test_twenty_peaks_make_nineteen_intervals(tmp_path: Path) -> None:
    """The minimum recording reaches the analyser with exactly nineteen intervals."""
    path = _ecg_record(tmp_path / "boundary.hea", n_beats=20)
    if find_spec("fluctara_engine") is None:
        _check_without_engine(path)
        return

    from fluctara_engine import RustHRVAnalyzer

    dsp = RustHRVAnalyzer(40)
    with WfdbReader(path) as reader:
        report = validate_hrv(reader, dsp=dsp)
        assert validate_hrv(reader) == report
    assert (report.source, report.signal_label, report.sample_rate) == ("boundary", "ECG0", 250.0)
    assert report.n_beats == 20
    assert dsp.buffer_len() == 19
    assert report.mean_hr_bpm == pytest.approx(100.0, abs=0.1)
    assert report.all_finite is True


def test_analyze_none_raises(tmp_path: Path) -> None:
    """A buffer of nine accepted intervals cannot supply the ten needed for metrics."""
    path = _ecg_record(tmp_path / "short.hea")
    if find_spec("fluctara_engine") is None:
        _check_without_engine(path)
        return

    from fluctara_engine import RustHRVAnalyzer

    dsp = RustHRVAnalyzer(9)
    with WfdbReader(path) as reader, pytest.raises(ValueError, match="no metrics"):
        validate_hrv(reader, dsp=dsp)
    assert dsp.buffer_len() == 9


def test_max_samples_limits_read(tmp_path: Path) -> None:
    """A cap can shorten the report window or put it below the minimum."""
    path = _ecg_record(tmp_path / "m.hea", n_beats=60)
    with WfdbReader(path) as reader, pytest.raises(ValueError, match="only 19 beats detected"):
        validate_hrv(reader, max_samples=150 * 19 + 75)
    if find_spec("fluctara_engine") is None:
        _check_without_engine(path)
        return
    with WfdbReader(path) as reader:
        full = validate_hrv(reader)
        capped = validate_hrv(reader, max_samples=150 * 30 + 75)
    assert full.n_beats == 60
    assert capped.n_beats == 30


def _check_without_engine(path: Path) -> None:
    """Check that a valid recording reaches the missing engine diagnostic."""
    assert find_spec("fluctara_engine") is None
    with (
        WfdbReader(path) as reader,
        pytest.raises(RuntimeError, match="validate_hrv requires the Rust engine"),
    ):
        validate_hrv(reader)


def test_default_dsp_without_rust_raises(tmp_path: Path) -> None:
    """Run the public replay path in an interpreter with no native module."""
    path = _ecg_record(tmp_path / "r.hea", n_beats=20)
    run_device_python(__file__, str(path), pythonpath=device_path_without_engine(tmp_path))


if __name__ == "__main__":
    _check_without_engine(Path(sys.argv[1]))
