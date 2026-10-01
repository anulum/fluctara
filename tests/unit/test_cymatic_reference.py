# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cymatics analytic reference tests
"""Independent special values and geometry verify the documented artistic models."""

from __future__ import annotations

import math

import numpy as np
import pytest
from pydantic import ValidationError

from fluctara.cymatics.reference import chladni_grid, faraday_grid, lissajous_points


def test_chladni_signed_corners_antisymmetry_and_zero_modes() -> None:
    """Pin orientation, signs, diagonal nodes, annotation and zero-field behaviour."""
    grid = np.asarray(chladni_grid(9, 2, 3, 440.0)).reshape(9, 9)
    assert grid[0, -1] == 1.0
    assert grid[-1, 0] == -1.0
    np.testing.assert_allclose(grid, -grid.T, atol=1e-15)
    np.testing.assert_array_equal(np.diag(grid), 0.0)
    assert chladni_grid(9, 2, 3, 0.0) == grid.ravel().tolist()
    assert chladni_grid(8, 20, 20, 20000.0) == [0.0] * 64


def test_faraday_known_polar_values_damping_and_bessel_zero() -> None:
    """Use J0(0), its first zero and the analytic exponential envelope."""
    grid = np.asarray(faraday_grid(9, 0.0, 0.0)).reshape(9, 9)
    assert grid[0, 0] == 1.0
    assert grid[4, 0] == -1.0
    assert grid[-1, 0] == 1.0
    damped = faraday_grid(9, 0.0, 1.0)
    assert damped[8] == pytest.approx(math.exp(-1), abs=1e-15)
    frequency = 2.4048255576957728 * 343.0 / (2.0 * math.pi * 10.0)
    assert faraday_grid(9, frequency, 0.0)[8] == pytest.approx(0.0, abs=2e-15)


def test_lissajous_circle_phase_and_inclusive_endpoints() -> None:
    """A quarter-turn x phase yields the five cardinal points of the unit circle."""
    points = lissajous_points(1.0, 1.0, math.pi / 2, 5)
    np.testing.assert_allclose(points, [(1, 0), (0, 1), (-1, 0), (0, -1), (1, 0)], atol=1e-15)
    endpoints = lissajous_points(0.25, 0.5, 0.0, 2)
    np.testing.assert_allclose(endpoints, [(0, 0), (1, 0)], atol=1e-15)


def test_reference_entry_points_validate_before_allocation() -> None:
    """Direct reference callers receive the same finite/resource restrictions."""
    with pytest.raises(ValidationError):
        chladni_grid(2**60, 2, 3, 440.0)
    with pytest.raises(ValidationError):
        faraday_grid(8, float("nan"), 0.0)
    with pytest.raises(ValidationError):
        lissajous_points(1.0, 1.0, 0.0, 2**60)
