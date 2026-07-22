# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test TCBO Validation Harness (logic)
"""TCBO harness-logic tests with an injected observer — no Rust engine required."""

from __future__ import annotations

import math
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import pytest

from fluctara.biometrics import processing as processing_module
from fluctara.replay.edf import EdfReader
from fluctara.replay.tcbo import validate_tcbo
from tests.unit._edf_fixture import write_edf


class _FakeTcbo:
    def __init__(self, p_values: Sequence[float], *, conscious: bool = True) -> None:
        self._p = list(p_values)
        self._i = 0
        self._conscious = conscious

    def push(self, theta: list[float]) -> None:
        pass

    def compute(self) -> float:
        value = self._p[self._i % len(self._p)]
        self._i += 1
        return value

    @property
    def is_conscious(self) -> bool:
        return self._conscious


def _eeg_edf(path: Path, n_channels: int = 3, samples: int = 60) -> Path:
    rng = np.linspace(-40.0, 40.0, samples)
    channels = [np.roll(rng, shift) for shift in range(n_channels)]
    return write_edf(path, channels, [samples] * n_channels, 1)


def test_healthy_report(tmp_path: Path) -> None:
    path = _eeg_edf(tmp_path / "t.edf")
    with EdfReader(path) as reader:
        report = validate_tcbo(reader, n_channels=3, window_size=10, observer=_FakeTcbo([0.2, 0.8]))
    assert report.n_channels == 3
    assert report.n_computes == 6  # 60 samples, window 10, hop 10
    assert report.p_h1_min == 0.2
    assert report.p_h1_max == 0.8
    assert report.conscious_fraction == 1.0
    assert report.all_finite is True
    assert report.within_bounds is True


def test_out_of_bounds_flagged(tmp_path: Path) -> None:
    path = _eeg_edf(tmp_path / "b.edf")
    with EdfReader(path) as reader:
        report = validate_tcbo(reader, window_size=10, observer=_FakeTcbo([1.5]))
    assert report.within_bounds is False


def test_non_finite_flagged(tmp_path: Path) -> None:
    path = _eeg_edf(tmp_path / "n.edf")
    with EdfReader(path) as reader:
        report = validate_tcbo(reader, window_size=10, observer=_FakeTcbo([math.nan]))
    assert report.all_finite is False


def test_unconscious_fraction(tmp_path: Path) -> None:
    path = _eeg_edf(tmp_path / "u.edf")
    with EdfReader(path) as reader:
        report = validate_tcbo(reader, window_size=10, observer=_FakeTcbo([0.1], conscious=False))
    assert report.conscious_fraction == 0.0


def test_channels_capped_to_file(tmp_path: Path) -> None:
    path = _eeg_edf(tmp_path / "c.edf", n_channels=2)
    with EdfReader(path) as reader:
        report = validate_tcbo(reader, n_channels=8, window_size=10, observer=_FakeTcbo([0.5]))
    assert report.n_channels == 2


def test_max_samples_limits(tmp_path: Path) -> None:
    path = _eeg_edf(tmp_path / "m.edf", samples=120)
    with EdfReader(path) as reader:
        report = validate_tcbo(reader, window_size=10, max_samples=40, observer=_FakeTcbo([0.5]))
    assert report.n_computes == 4  # 40 samples, window 10, hop 10


def test_too_few_samples_raises(tmp_path: Path) -> None:
    path = _eeg_edf(tmp_path / "few.edf", samples=8)
    with EdfReader(path) as reader, pytest.raises(ValueError, match="at least 10 samples"):
        validate_tcbo(reader, window_size=10, observer=_FakeTcbo([0.5]))


def test_no_compute_window_raises(tmp_path: Path) -> None:
    path = _eeg_edf(tmp_path / "hop.edf", samples=60)
    with EdfReader(path) as reader, pytest.raises(ValueError, match="no p_h1 computed"):
        validate_tcbo(reader, window_size=50, hop=100, observer=_FakeTcbo([0.5]))


def test_default_observer_without_rust_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(processing_module, "_HAS_RUST", False)
    path = _eeg_edf(tmp_path / "r.edf")
    with EdfReader(path) as reader, pytest.raises(RuntimeError, match="requires the Rust engine"):
        validate_tcbo(reader, window_size=10)
