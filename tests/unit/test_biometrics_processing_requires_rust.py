# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Biometrics Engine Requires Rust
"""Fallback-contract tests: without the Rust engine every biometrics operation
raises RuntimeError via ``_require_rust``.

These run only when the Rust extension is absent; in a Rust-enabled build the
raise branches are unreachable, so the whole module is skipped. Their sole
purpose is to pin the no-Rust degradation path, which the Rust-required suite in
``test_biometrics_engine`` cannot exercise.
"""

from __future__ import annotations

import pytest

from fluctara.biometrics.processing import (
    _HAS_RUST,
    BiometricsAnalyzer,
    ClosedLoopController,
)

pytestmark = pytest.mark.skipif(
    _HAS_RUST, reason="Rust engine built — raise paths only run without Rust"
)


class TestBiometricsAnalyzerRequiresRust:
    """``BiometricsAnalyzer`` construction and static methods raise without Rust."""

    def test_engine_construction_raises(self) -> None:
        with pytest.raises(RuntimeError, match="requires the Rust engine"):
            BiometricsAnalyzer()

    def test_coherence_index_raises(self) -> None:
        with pytest.raises(RuntimeError, match="requires the Rust engine"):
            BiometricsAnalyzer.coherence_index([1.0], [1.0])

    def test_pearson_correlation_raises(self) -> None:
        with pytest.raises(RuntimeError, match="requires the Rust engine"):
            BiometricsAnalyzer.pearson_correlation([1.0], [1.0])

    def test_phi_approximation_raises(self) -> None:
        with pytest.raises(RuntimeError, match="requires the Rust engine"):
            BiometricsAnalyzer.phi_approximation([[1.0]])

    def test_biquad_filter_raises(self) -> None:
        with pytest.raises(RuntimeError, match="requires the Rust engine"):
            BiometricsAnalyzer.biquad_filter("lowpass", 44100.0, 1000.0)


class TestClosedLoopControllerRequiresRust:
    """``ClosedLoopController`` construction and static methods raise without Rust."""

    def test_engine_construction_raises(self) -> None:
        with pytest.raises(RuntimeError, match="requires the Rust engine"):
            ClosedLoopController()

    def test_pid_controller_raises(self) -> None:
        with pytest.raises(RuntimeError, match="requires the Rust engine"):
            ClosedLoopController.pid_controller(1.0, 0.1, 0.01)
