# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Coherence Audit against scpn-phase-orchestrator
"""Exercise the default scpn-phase-orchestrator adapter on a synthetic multi-channel EDF.

Skipped unless the optional validation extra is installed, mirroring the Rust-gated
suites; the pure harness logic is covered separately with a fake auditor.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from fluctara.replay.annotations import Annotation
from fluctara.replay.coherence import _HAS_SPO, _SpoCoherenceAuditor, validate_coherence
from fluctara.replay.edf import EdfReader
from tests.unit._edf_fixture import write_edf

pytestmark = pytest.mark.skipif(not _HAS_SPO, reason="scpn-phase-orchestrator extra not installed")

_FS = 100
_N_RECORDS = 6


def _coupled_edf(path: Path) -> Path:
    """Two phase-locked 10 Hz channels — genuine inter-channel coherence."""
    time = np.arange(_FS * _N_RECORDS) / _FS
    channels = [
        40.0 * np.sin(2 * np.pi * 10.0 * time),
        40.0 * np.sin(2 * np.pi * 10.0 * time + 0.4),
    ]
    return write_edf(path, channels, [_FS, _FS], _N_RECORDS)


def test_default_adapter_scores_within_bounds(tmp_path: Path) -> None:
    """The default scpn-phase-orchestrator adapter scores phase-locked channels above 0.5."""
    path = _coupled_edf(tmp_path / "coupled.edf")
    with EdfReader(path) as reader:
        report = validate_coherence(
            reader,
            [Annotation(0.0, 4.0, "W")],
            channels=(0, 1),
            window_seconds=4.0,
            epoch_seconds=1.0,
            n_surrogates=32,
            seed=0,
        )
    assert len(report.windows) == 1
    window = report.windows[0]
    assert report.all_finite is True
    assert report.within_bounds is True
    assert 0.0 <= window.coherence_r <= 1.0
    assert 0.0 <= window.surrogate_p <= 1.0
    # A phase-locked pair should reach high coherence.
    assert window.coherence_r > 0.5


def test_adapter_methods_are_typed_and_bounded() -> None:
    """Adapter ``kuramoto_r`` and ``surrogate_pvalue`` return bounded float64 outputs."""
    auditor = _SpoCoherenceAuditor()
    rng = np.random.default_rng(0)
    phases = rng.uniform(-np.pi, np.pi, (2, 400))
    weights = np.ones((2, 4))
    r = auditor.kuramoto_r(phases, weights, epoch_seconds=1.0, fs=_FS)
    assert r.dtype == np.float64
    assert r.shape[0] == 4
    p = auditor.surrogate_pvalue(0.9, [0.1, 0.2, 0.3])
    assert isinstance(p, float)
    assert 0.0 <= p <= 1.0
