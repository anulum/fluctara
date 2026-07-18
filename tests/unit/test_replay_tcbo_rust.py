# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test TCBO Validation Harness (Rust engine)
"""Exercise the default Rust-backed TCBO observer path on a synthetic multi-channel EDF."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from tests.unit._edf_fixture import write_edf

from fluctara.biometrics.processing import _HAS_RUST
from fluctara.replay.edf import EdfReader
from fluctara.replay.tcbo import validate_tcbo

pytestmark = pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not built")


def _oscillatory_edf(path: Path, n_channels: int = 6, samples: int = 512) -> Path:
    t = np.arange(samples) / 256.0
    channels = [
        40.0 * np.sin(2 * np.pi * 10.0 * t + phase) for phase in np.linspace(0.0, np.pi, n_channels)
    ]
    return write_edf(path, channels, [samples] * n_channels, 1)


def test_real_tcbo_within_bounds(tmp_path: Path) -> None:
    path = _oscillatory_edf(tmp_path / "osc.edf")
    with EdfReader(path) as reader:
        report = validate_tcbo(reader, n_channels=6, window_size=50)
    assert report.n_computes >= 1
    assert report.n_channels == 6
    assert report.all_finite is True
    assert report.within_bounds is True
    assert 0.0 <= report.p_h1_mean <= 1.0
