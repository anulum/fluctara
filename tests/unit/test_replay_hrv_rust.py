# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test HRV Validation Harness (Rust engine)
"""Exercise the default Rust-backed HRV path on a synthetic ECG with real variability.

Runs only where the engine is built; mirrors the real-corpus check that MIT-BIH ECG
stays within physiological bounds (see `tools/offline_hrv_validation.py`)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from fluctara.biometrics.processing import _HAS_RUST
from fluctara.replay.hrv import validate_hrv
from fluctara.replay.wfdb import WfdbReader
from tests.unit._wfdb_fixture import write_wfdb

pytestmark = pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not built")


def _jittered_ecg(n_beats: int = 60, base_period: int = 150) -> np.ndarray:
    # Deterministic beat-to-beat variability so RMSSD/SDNN are strictly positive.
    periods = base_period + (12 * np.sin(np.arange(n_beats))).astype(int)
    centres = np.cumsum(periods)
    signal = np.zeros(int(centres[-1]) + base_period, dtype=np.int32)
    spike = np.array([-120, 180, 600, 180, -120], dtype=np.int32)
    for centre in centres:
        signal[centre - 2 : centre + 3] += spike
    return signal


def test_real_hrv_within_bounds(tmp_path: Path) -> None:
    path = write_wfdb(tmp_path / "ecg.hea", [_jittered_ecg()], fmt=16, sample_rate=250.0)
    with WfdbReader(path) as reader:
        report = validate_hrv(reader)  # default Rust analyser
    assert report.n_beats >= 20
    assert report.all_finite is True
    assert report.within_bounds is True
    assert 30.0 <= report.mean_hr_bpm <= 200.0
    assert report.rmssd_ms > 0.0
    assert report.sdnn_ms > 0.0
