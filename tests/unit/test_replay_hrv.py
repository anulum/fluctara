# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test HRV Validation Harness (logic)
"""HRV harness-logic tests with an injected analyser — no Rust engine required."""

from __future__ import annotations

import math
from collections.abc import Mapping
from pathlib import Path

import numpy as np
import pytest

from fluctara.biometrics import processing as processing_module
from fluctara.replay.hrv import validate_hrv
from fluctara.replay.wfdb import WfdbReader
from tests.unit._wfdb_fixture import write_wfdb

_HEALTHY = {
    "mean_hr_bpm": 75.0,
    "rmssd_ms": 40.0,
    "sdnn_ms": 50.0,
    "hf_power": 500.0,
    "lf_hf_ratio": 1.5,
}


class _FakeHrvDsp:
    def __init__(self, metrics: Mapping[str, object] | None) -> None:
        self._metrics = metrics
        self.count = 0

    def add_rr_interval(self, rr_ms: float) -> None:
        self.count += 1

    def analyze(self) -> Mapping[str, object] | None:
        return self._metrics


def _beat_ecg(period: int, n_beats: int) -> np.ndarray:
    n = period * (n_beats + 1)
    signal = np.zeros(n, dtype=np.int32)
    spike = np.array([-120, 180, 600, 180, -120], dtype=np.int32)
    for beat in range(1, n_beats + 1):
        centre = beat * period
        signal[centre - 2 : centre + 3] += spike
    return signal


def _ecg_record(path: Path, n_beats: int = 30, period: int = 150) -> Path:
    return write_wfdb(path, [_beat_ecg(period, n_beats)], fmt=16, sample_rate=250.0)


def test_healthy_report(tmp_path: Path) -> None:
    path = _ecg_record(tmp_path / "h.hea")
    with WfdbReader(path) as reader:
        report = validate_hrv(reader, dsp=_FakeHrvDsp(_HEALTHY))
    assert report.source == "h"
    assert report.signal_label == "ECG0"
    assert report.n_beats >= 20
    assert report.mean_hr_bpm == 75.0
    assert report.all_finite is True
    assert report.within_bounds is True


@pytest.mark.parametrize(
    "override",
    [
        {"rmssd_ms": -1.0},
        {"sdnn_ms": 0.0},
        {"hf_power": -5.0},
        {"lf_hf_ratio": -0.1},
        {"mean_hr_bpm": 500.0},
        {"mean_hr_bpm": 5.0},
    ],
)
def test_out_of_bounds_flagged(tmp_path: Path, override: dict[str, float]) -> None:
    path = _ecg_record(tmp_path / "b.hea")
    metrics = {**_HEALTHY, **override}
    with WfdbReader(path) as reader:
        report = validate_hrv(reader, dsp=_FakeHrvDsp(metrics))
    assert report.within_bounds is False


def test_non_finite_flagged(tmp_path: Path) -> None:
    path = _ecg_record(tmp_path / "n.hea")
    metrics = {**_HEALTHY, "rmssd_ms": math.nan}
    with WfdbReader(path) as reader:
        report = validate_hrv(reader, dsp=_FakeHrvDsp(metrics))
    assert report.all_finite is False


def test_analyze_none_raises(tmp_path: Path) -> None:
    path = _ecg_record(tmp_path / "x.hea")
    with WfdbReader(path) as reader, pytest.raises(ValueError, match="no metrics"):
        validate_hrv(reader, dsp=_FakeHrvDsp(None))


@pytest.mark.parametrize("reading", ["40.0", True, None])
def test_a_reading_that_is_not_a_number_is_refused(tmp_path: Path, reading: object) -> None:
    """An analyser reading that is not a real number is refused, not coerced."""
    path = _ecg_record(tmp_path / "x.hea")
    metrics = {**_HEALTHY, "rmssd_ms": reading}
    with WfdbReader(path) as reader, pytest.raises(ValueError, match="'rmssd_ms' is not a number"):
        validate_hrv(reader, dsp=_FakeHrvDsp(metrics))


def test_a_missing_reading_is_refused(tmp_path: Path) -> None:
    """An analyser that omits a reading fails loudly."""
    path = _ecg_record(tmp_path / "x.hea")
    metrics = {key: value for key, value in _HEALTHY.items() if key != "sdnn_ms"}
    with WfdbReader(path) as reader, pytest.raises(KeyError, match="sdnn_ms"):
        validate_hrv(reader, dsp=_FakeHrvDsp(metrics))


def test_too_few_beats_raises(tmp_path: Path) -> None:
    path = _ecg_record(tmp_path / "few.hea", n_beats=5)
    with WfdbReader(path) as reader, pytest.raises(ValueError, match="beats detected"):
        validate_hrv(reader, dsp=_FakeHrvDsp(_HEALTHY))


def test_max_samples_limits_read(tmp_path: Path) -> None:
    path = _ecg_record(tmp_path / "m.hea", n_beats=60, period=150)
    with WfdbReader(path) as reader:
        full = validate_hrv(reader, dsp=_FakeHrvDsp(_HEALTHY))
        capped = validate_hrv(reader, max_samples=150 * 30, dsp=_FakeHrvDsp(_HEALTHY))
    assert capped.n_beats < full.n_beats
    assert capped.n_beats >= 20


def test_default_dsp_without_rust_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(processing_module, "_HAS_RUST", False)
    path = _ecg_record(tmp_path / "r.hea")
    with WfdbReader(path) as reader, pytest.raises(RuntimeError, match="requires the Rust engine"):
        validate_hrv(reader)
