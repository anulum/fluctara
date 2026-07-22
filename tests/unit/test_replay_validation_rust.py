# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test DSP Validation Harness (Rust engine)
"""Exercise the default Rust-backed DSP path of the validation harness.

Runs only where the engine is built; confirms the real DSP behaves within physical
bounds on a synthetic multi-band EDF (the same guarantee asserted on the real
CHB-MIT corpus by ``tools/offline_dsp_validation.py``)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from fluctara.biometrics.processing import _HAS_RUST
from fluctara.replay.edf import EdfReader
from fluctara.replay.validation import validate_eeg
from tests.unit._edf_fixture import write_edf

pytestmark = pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not built")


def _multiband_edf(path: Path) -> Path:
    sample_rate = 256.0
    n = 256 * 4
    t = np.arange(n) / sample_rate
    channels = [30.0 * np.sin(2 * np.pi * freq * t) for freq in (4.0, 10.0, 20.0, 6.0)]
    return write_edf(path, channels, [256, 256, 256, 256], 4, labels=["C4", "C10", "C20", "C6"])


def test_real_dsp_stays_within_bounds(tmp_path: Path) -> None:
    path = _multiband_edf(tmp_path / "band.edf")
    with EdfReader(path) as reader:
        report = validate_eeg(reader, window_size=256)  # default Rust DSP
    assert report.n_windows == 4
    assert report.reference_label == "C4"
    assert report.all_finite is True
    assert report.within_bounds is True
    # 10 Hz channel: the peak detector should land in the alpha band on that channel.
    with EdfReader(path) as reader:
        alpha_report = validate_eeg(reader, reference_signal=1, window_size=256)
    assert 8.0 <= alpha_report.peak_frequency_mean_hz <= 12.0
