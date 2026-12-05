# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test DSP Validation Harness (logic)
"""Harness-logic tests with an injected DSP — no Rust engine required.

Covers window framing, aggregation, and every sanity verdict branch (including the
out-of-bounds / non-finite paths the real Rust DSP would never emit) by feeding a
controllable fake DSP. The Rust-backed path is exercised separately in
``test_replay_validation_rust.py``.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from pathlib import Path

import numpy as np
import pytest

from fluctara.biometrics import processing as processing_module
from fluctara.replay.edf import EdfReader
from fluctara.replay.validation import validate_eeg
from tests.unit._edf_fixture import write_edf

_BANDS = ("delta", "theta", "alpha", "beta", "gamma")


class _FakeDsp:
    """Controllable EegDsp stand-in for exercising the harness logic."""

    def __init__(
        self,
        *,
        band: float = 1.0,
        peak: float | None = 10.0,
        artifact: bool = False,
        phi: float = 0.3,
    ) -> None:
        self._band = band
        self._peak = peak
        self._artifact = artifact
        self._phi = phi

    def band_powers(self, window: list[float]) -> Mapping[str, object]:
        powers: dict[str, object] = {band: self._band for band in _BANDS}
        powers["dominant"] = "alpha"
        return powers

    def peak_frequency(self, window: list[float]) -> float | None:
        return self._peak

    def has_artifact(self, window: list[float]) -> bool:
        return self._artifact

    def phi(self, channels: list[list[float]]) -> float:
        return self._phi


def _two_channel_edf(path: Path, n_records: int = 2, spr: int = 256) -> Path:
    rng = np.linspace(-50.0, 50.0, spr * n_records)
    return write_edf(path, [rng, rng[::-1].copy()], [spr, spr], n_records, labels=["A", "B"])


def test_report_shape_and_healthy_verdicts(tmp_path: Path) -> None:
    path = _two_channel_edf(tmp_path / "v.edf")
    with EdfReader(path) as reader:
        report = validate_eeg(reader, window_size=256, dsp=_FakeDsp(band=2.0, peak=10.0, phi=0.4))
    assert report.n_windows == 2
    assert report.reference_label == "A"
    assert report.phi_labels == ("A", "B")
    assert report.band_power_means == {band: 2.0 for band in _BANDS}
    assert report.peak_frequency_mean_hz == 10.0
    assert report.artifact_rate == 0.0
    assert report.phi_mean == pytest.approx(0.4)
    assert report.all_finite is True
    assert report.within_bounds is True


def test_negative_band_power_flags_out_of_bounds(tmp_path: Path) -> None:
    path = _two_channel_edf(tmp_path / "n.edf")
    with EdfReader(path) as reader:
        report = validate_eeg(reader, dsp=_FakeDsp(band=-1.0))
    assert report.within_bounds is False
    assert report.all_finite is True


class _LabelledBandDsp(_FakeDsp):
    """An analyser whose alpha band arrives as a label instead of a power."""

    def band_powers(self, window: list[float]) -> Mapping[str, object]:
        powers = dict(super().band_powers(window))
        powers["alpha"] = "high"
        return powers


def test_a_band_power_that_is_not_a_number_is_refused(tmp_path: Path) -> None:
    """A band power that is not a real number is refused, not coerced."""
    path = _two_channel_edf(tmp_path / "l.edf")
    with EdfReader(path) as reader, pytest.raises(ValueError, match="'alpha' is not a number"):
        validate_eeg(reader, dsp=_LabelledBandDsp())


def test_peak_above_nyquist_flags_out_of_bounds(tmp_path: Path) -> None:
    path = _two_channel_edf(tmp_path / "p.edf")
    with EdfReader(path) as reader:  # sample_rate 256 → Nyquist 128
        report = validate_eeg(reader, dsp=_FakeDsp(peak=1000.0))
    assert report.within_bounds is False


def test_negative_phi_flags_out_of_bounds(tmp_path: Path) -> None:
    path = _two_channel_edf(tmp_path / "q.edf")
    with EdfReader(path) as reader:
        report = validate_eeg(reader, dsp=_FakeDsp(phi=-0.5))
    assert report.within_bounds is False


@pytest.mark.parametrize(
    "dsp",
    [
        _FakeDsp(band=math.nan),
        _FakeDsp(peak=math.nan),
        _FakeDsp(phi=math.nan),
    ],
)
def test_non_finite_flags_all_finite_false(tmp_path: Path, dsp: _FakeDsp) -> None:
    path = _two_channel_edf(tmp_path / "f.edf")
    with EdfReader(path) as reader:
        report = validate_eeg(reader, dsp=dsp)
    assert report.all_finite is False


def test_peak_none_is_not_counted(tmp_path: Path) -> None:
    path = _two_channel_edf(tmp_path / "np.edf")
    with EdfReader(path) as reader:
        report = validate_eeg(reader, dsp=_FakeDsp(peak=None))
    assert report.peak_frequency_mean_hz == 0.0
    assert report.peak_frequency_min_hz == 0.0
    assert report.peak_frequency_max_hz == 0.0


def test_artifact_rate(tmp_path: Path) -> None:
    path = _two_channel_edf(tmp_path / "a.edf")
    with EdfReader(path) as reader:
        report = validate_eeg(reader, dsp=_FakeDsp(artifact=True))
    assert report.artifact_rate == 1.0


def test_max_windows_cap(tmp_path: Path) -> None:
    path = _two_channel_edf(tmp_path / "m.edf", n_records=8, spr=128)
    with EdfReader(path) as reader:
        report = validate_eeg(reader, window_size=128, max_windows=3, dsp=_FakeDsp())
    assert report.n_windows == 3


def test_custom_reference_and_phi_signals(tmp_path: Path) -> None:
    path = _two_channel_edf(tmp_path / "c.edf")
    with EdfReader(path) as reader:
        report = validate_eeg(
            reader, reference_signal=1, phi_signals=(1,), window_size=256, dsp=_FakeDsp()
        )
    assert report.reference_label == "B"
    assert report.phi_labels == ("B",)


def test_signal_shorter_than_window_raises(tmp_path: Path) -> None:
    path = write_edf(tmp_path / "s.edf", [np.zeros(100)], [100], 1)
    with EdfReader(path) as reader, pytest.raises(ValueError, match="shorter than one"):
        validate_eeg(reader, window_size=256, dsp=_FakeDsp())


def test_default_dsp_without_rust_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Force the no-Rust branch even when the engine is built locally.
    monkeypatch.setattr(processing_module, "_HAS_RUST", False)
    path = _two_channel_edf(tmp_path / "r.edf")
    with EdfReader(path) as reader, pytest.raises(RuntimeError, match="requires the Rust engine"):
        validate_eeg(reader, window_size=256)
