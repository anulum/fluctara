# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Native Vietoris-Rips numerical stability tests
"""Regression tests for Vietoris-Rips non-finite filtering and extreme scales."""

from __future__ import annotations

import math

import fluctara_engine
import pytest


def _circle(n: int, radius: float) -> list[list[float]]:
    return [
        [radius * math.cos(2.0 * math.pi * i / n), radius * math.sin(2.0 * math.pi * i / n)]
        for i in range(n)
    ]


def test_topological_summary_is_scale_invariant_at_extreme_magnitudes() -> None:
    """Distances at 1e200 and 1e-200 must neither overflow nor underflow."""

    unit = fluctara_engine.compute_topological_summary(_circle(16, 1.0), 16, 60_000.0)
    assert unit["h1_count"] == 1
    assert unit["phi_e"] is not None

    for scale in (1e200, 1e-200):
        summary = fluctara_engine.compute_topological_summary(_circle(16, scale), 16, 60_000.0)
        assert summary["truncated_by_budget"] is False
        assert summary["h0_count"] == 15
        assert summary["h1_count"] == 1
        assert summary["phi_e"] == pytest.approx(unit["phi_e"], abs=1e-12)
        assert summary["loop_dominance"] == pytest.approx(unit["loop_dominance"], abs=1e-12)


def test_topological_summary_filters_nonfinite_outliers() -> None:
    """NaN and Inf coordinates must be filtered out without corrupting H0 or H1."""

    cloud = [
        [0.0, 0.0],
        [1.0, 0.0],
        [1.0, 1.0],
        [0.0, 1.0],
        [float("nan"), 0.5],
        [float("inf"), -0.5],
    ]
    summary = fluctara_engine.compute_topological_summary(cloud, 16, 60_000.0)
    assert summary["original_point_count"] == 4
    assert summary["point_count"] == 4
    assert summary["h0_count"] == 3
    assert summary["h1_count"] == 1
    assert summary["h1_max_lifetime"] == pytest.approx(math.sqrt(2.0) - 1.0, abs=1e-12)
