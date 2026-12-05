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

from fluctara.biometrics.processing import _HAS_RUST
from fluctara.replay.edf import EdfReader
from fluctara.replay.tcbo import validate_tcbo
from tests.unit._edf_fixture import write_edf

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


def test_tcbo_observer_circular_embedding_and_shift_invariance() -> None:
    """RustTCBOObserver.compute matches circular topology_summary and is 2pi shift-invariant."""
    import math

    from fluctara_engine import RustTCBOObserver

    obs_a = RustTCBOObserver(
        n=4, beta=0.5, window_size=24, embed_dim=2, tau_delay=1, subsample_max=24
    )
    obs_b = RustTCBOObserver(
        n=4, beta=0.5, window_size=24, embed_dim=2, tau_delay=1, subsample_max=24
    )
    for step in range(30):
        base = (step * math.tau / 24.0) % math.tau
        obs_a.push([(base + ch * 0.7) % math.tau for ch in range(4)])
        obs_b.push([(base + ch * 0.7 + 1.234) % math.tau for ch in range(4)])

    p_a = obs_a.compute()
    p_b = obs_b.compute()
    summary = obs_a.topology_summary(24, 60000.0)
    h1_max = summary["h1_max_lifetime"]
    assert h1_max is not None
    expected_h1 = float(h1_max)
    expected_p = 1.0 / (1.0 + math.exp(-0.5 * expected_h1))
    assert obs_a.s_h1 == pytest.approx(expected_h1, abs=1e-12)
    assert p_a == pytest.approx(expected_p, abs=1e-12)
    assert p_a == pytest.approx(p_b, abs=1e-12)

    with pytest.raises(ValueError, match="embed_dim >= 1"):
        RustTCBOObserver(n=4, embed_dim=0)
    with pytest.raises(ValueError, match="n must be at least 1"):
        RustTCBOObserver(n=0)


def test_tcbo_controller_unwinds_and_validates_bounds() -> None:
    """current_kappa is the fixed baseline on every call, not the previous output."""
    from fluctara_engine import RustTCBOController

    baseline = 1.0
    ctrl = RustTCBOController(tau_h1=0.72, kp=0.8, ki=0.2, kappa_max=5.0)
    # e = 0.52. One step stores integral 0.26: 1 + 0.416 + 0.052 = 1.468.
    # The next call still passes the baseline, with integral 0.52: 1.52.
    first = ctrl.step(0.2, baseline, 0.5)
    second = ctrl.step(0.2, baseline, 0.5)
    assert first == pytest.approx(1.468)
    assert second == pytest.approx(1.52)

    fed = RustTCBOController(tau_h1=0.72, kp=0.8, ki=0.2, kappa_max=5.0)
    first_fed = fed.step(0.2, baseline, 0.5)
    second_fed = fed.step(0.2, first_fed, 0.5)
    assert second_fed == pytest.approx(1.988)
    assert second_fed != pytest.approx(second)

    # Sustained surplus uses the same baseline and unwinds below it.
    surplus = baseline
    for _ in range(60):
        surplus = ctrl.step(1.0, baseline, 0.5)
    assert surplus < baseline
    assert surplus < 5.0

    with pytest.raises(ValueError, match="kappa_min"):
        RustTCBOController(kappa_max=-1.0)
