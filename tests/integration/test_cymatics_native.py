# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actual native cymatics adapter tests
"""Compiled-runtime geometric and bounded-refusal parity through the real FFI."""

from __future__ import annotations

import math

import numpy as np
import pytest

from fluctara.cymatics.contracts import MODEL_VERSION
from fluctara.cymatics.reference import chladni_grid, faraday_grid, lissajous_points

native = pytest.importorskip(
    "fluctara_engine", reason="requires the actual compiled Rust installation"
)


@pytest.mark.parametrize("resolution", [8, 9, 45, 128, 256])
@pytest.mark.parametrize(
    ("m", "n", "frequency"), [(2, 3, 0.0), (3, 5, 440.0), (20, 19, 20000.0), (20, 20, 1000.0)]
)
def test_native_modal_grid_matches_signed_reference(
    resolution: int, m: int, n: int, frequency: float
) -> None:
    """Exercise actual FFI over gallery grids, boundary modes and the exact zero field."""
    assert native.py_cymatics_model_version() == MODEL_VERSION
    actual = native.py_chladni_pattern(resolution, n, m, frequency)
    np.testing.assert_allclose(
        actual, chladni_grid(resolution, m, n, frequency), atol=2e-12, rtol=2e-12
    )
    if m == n:
        assert actual == [0.0] * resolution**2


@pytest.mark.parametrize("resolution", [8, 9, 45, 128, 256])
@pytest.mark.parametrize(("frequency", "damping"), [(0.0, 0.0), (80.0, 0.1), (20000.0, 100.0)])
def test_native_polar_field_matches_reference(
    resolution: int, frequency: float, damping: float
) -> None:
    """Compare independently maintained J0 implementations across the bounded domain."""
    actual = native.py_faraday_pattern(resolution, frequency, damping)
    np.testing.assert_allclose(
        actual, faraday_grid(resolution, frequency, damping), atol=2e-12, rtol=2e-12
    )
    assert actual[0] == 1.0


@pytest.mark.parametrize(
    ("fx", "fy", "phase", "points"),
    [
        (1.0, 1.0, math.pi / 2, 5),
        (0.25, 0.5, 0.0, 2),
        (3.0, 4.0, 0.5, 1000),
        (20000.0, 19999.0, 1e6, 4096),
        (1.0, 1.0, -1e6, 3),
    ],
)
def test_native_curve_has_phase_on_x_and_inclusive_endpoints(
    fx: float, fy: float, phase: float, points: int
) -> None:
    """Real native points preserve phase axis and the complete parameter turn."""
    actual = native.py_lissajous_pattern(fx, fy, phase, points)
    np.testing.assert_allclose(
        actual, lissajous_points(fx, fy, phase, points), atol=2e-12, rtol=2e-12
    )
    assert actual[0][0] == pytest.approx(math.sin(phase))
    assert actual[-1][1] == pytest.approx(math.sin(fy * 2 * math.pi))


def test_native_polar_endpoints_are_exact_at_every_allowed_resolution() -> None:
    """The outer unit radius and closing angular row survive floating point rounding."""
    for resolution in range(8, 257):
        field = native.py_faraday_pattern(resolution, 0.0, 1.0)
        assert field[resolution - 1] == math.exp(-1.0)
        assert field[:resolution] == field[-resolution:]


@pytest.mark.parametrize(
    ("name", "args", "refusal"),
    [
        ("py_chladni_pattern", (0, 2, 3, 440.0), "Resolution must be an integer from 8 to 256"),
        (
            "py_chladni_pattern",
            (2**100, 2, 3, 440.0),
            "Resolution must be an integer from 8 to 256",
        ),
        ("py_chladni_pattern", (8.0, 2, 3, 440.0), "Resolution must be an integer from 8 to 256"),
        ("py_chladni_pattern", (True, 2, 3, 440.0), "Resolution must be an integer from 8 to 256"),
        ("py_chladni_pattern", (8, True, 3, 440.0), "Mode numbers must be integers from 1 to 20"),
        ("py_chladni_pattern", (8, 2, True, 440.0), "Mode numbers must be integers from 1 to 20"),
        ("py_chladni_pattern", (8, 2**40, 3, 440.0), "Mode numbers must be integers from 1 to 20"),
        ("py_chladni_pattern", (8, 2, 2**40, 440.0), "Mode numbers must be integers from 1 to 20"),
        (
            "py_chladni_pattern",
            (8, 2, 3, float("nan")),
            "Frequency must be finite and between 0 and 20000",
        ),
        ("py_chladni_pattern", (8, 2, 3, True), "Frequency must be finite and between 0 and 20000"),
        (
            "py_chladni_pattern",
            (8, 2, 3, 2**4096),
            "Frequency must be finite and between 0 and 20000",
        ),
        (
            "py_chladni_pattern",
            (8, 2, 3, "private-probe"),
            "Frequency must be finite and between 0 and 20000",
        ),
        ("py_faraday_pattern", (257, 80.0, 0.1), "Resolution must be an integer from 8 to 256"),
        ("py_faraday_pattern", (True, 80.0, 0.1), "Resolution must be an integer from 8 to 256"),
        ("py_faraday_pattern", (8, True, 0.1), "Frequency must be finite and between 0 and 20000"),
        (
            "py_faraday_pattern",
            (8, float("inf"), 0.1),
            "Frequency must be finite and between 0 and 20000",
        ),
        ("py_faraday_pattern", (8, 80.0, -1.0), "Damping must be finite and between 0 and 100"),
        ("py_faraday_pattern", (8, 80.0, True), "Damping must be finite and between 0 and 100"),
        (
            "py_lissajous_pattern",
            (0.0, 1.0, 0.0, 2),
            "Lissajous frequencies must be finite, positive and at most 20000",
        ),
        (
            "py_lissajous_pattern",
            (True, 1.0, 0.0, 2),
            "Lissajous frequencies must be finite, positive and at most 20000",
        ),
        (
            "py_lissajous_pattern",
            (1.0, True, 0.0, 2),
            "Lissajous frequencies must be finite, positive and at most 20000",
        ),
        (
            "py_lissajous_pattern",
            (1.0, 1.0, float("nan"), 2),
            "Phase must be finite and between -1000000 and 1000000",
        ),
        (
            "py_lissajous_pattern",
            (1.0, 1.0, True, 2),
            "Phase must be finite and between -1000000 and 1000000",
        ),
        (
            "py_lissajous_pattern",
            (1.0, 1.0, 0.0, 1),
            "Point count must be an integer from 2 to 4096",
        ),
        (
            "py_lissajous_pattern",
            (1.0, 1.0, 0.0, -1),
            "Point count must be an integer from 2 to 4096",
        ),
        (
            "py_lissajous_pattern",
            (1.0, 1.0, 0.0, "private-probe"),
            "Point count must be an integer from 2 to 4096",
        ),
    ],
)
def test_actual_native_refusals_are_bounded_and_fixed(
    name: str, args: tuple[object, ...], refusal: str
) -> None:
    """Native clients cannot bypass strict type/finite/allocation limits."""
    with pytest.raises(ValueError) as rejected:
        getattr(native, name)(*args)
    assert str(rejected.value) == refusal
