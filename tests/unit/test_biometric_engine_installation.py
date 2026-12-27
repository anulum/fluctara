# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Biometric engine installation
"""Exercise the public biometrics operations with the native package absent."""

from __future__ import annotations

from collections.abc import Callable
from importlib.util import find_spec
from pathlib import Path

import pytest

from fluctara.biometrics.processing import BiometricsAnalyzer, ClosedLoopController
from tests.device_python import device_path_without_engine, run_device_python


class TestRequireRustGuard:
    """Check the missing engine contract in both full and Python-only installations."""

    def test_require_rust_raises_when_unavailable(self, tmp_path: Path) -> None:
        """Use the current interpreter if the package is already absent."""
        if find_spec("fluctara_engine") is None:
            _check_refusals()
        else:
            run_device_python(__file__, pythonpath=device_path_without_engine(tmp_path))


def _check_refusals() -> None:
    """Require every entry point to identify the operation that needs the native engine."""
    assert find_spec("fluctara_engine") is None
    signal = [0.0, 1.0, 0.0, 1.0] * 16
    rr = [800.0, 820.0, 840.0, 810.0] * 16
    operations: tuple[tuple[str, Callable[[], object]], ...] = (
        ("BiometricsAnalyzer", BiometricsAnalyzer),
        ("ClosedLoopController", ClosedLoopController),
        ("permutation_entropy", lambda: BiometricsAnalyzer.permutation_entropy(signal)),
        ("classify_artifact", lambda: BiometricsAnalyzer.classify_artifact(signal)),
        ("biquad_filter", lambda: BiometricsAnalyzer.biquad_filter("lowpass", 256.0, 40.0)),
        ("coherence_index", lambda: BiometricsAnalyzer.coherence_index(rr, signal)),
        ("pearson_correlation", lambda: BiometricsAnalyzer.pearson_correlation(signal, rr)),
        ("phi_approximation", lambda: BiometricsAnalyzer.phi_approximation([signal, rr])),
        ("heart_brain_coherence", lambda: BiometricsAnalyzer.heart_brain_coherence(rr, signal)),
        ("pid_controller", lambda: ClosedLoopController.pid_controller(1.0, 0.0, 0.0)),
    )
    for name, operation in operations:
        with pytest.raises(RuntimeError, match=rf"^{name} requires the Rust engine\."):
            operation()


if __name__ == "__main__":
    _check_refusals()
