# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — NumPy chaos fallback tests
"""Public numerical contracts for the standalone NumPy chaos fallback."""

from __future__ import annotations

import numpy as np
import pytest

from fluctara.audio.chaos import chaos_amplitude, chaos_modulation, chaos_trajectory


def _assert_finite_trajectory(attractor: str) -> None:
    trajectory = chaos_trajectory(attractor, 0.001, (0.1, 0.1, 0.1), 8)

    assert trajectory.shape == (8,)
    assert trajectory.dtype == np.float64
    assert np.isfinite(trajectory).all()


def test_lorenz_attractor_produces_a_finite_trajectory() -> None:
    _assert_finite_trajectory("lorenz")


def test_rossler_attractor_produces_a_finite_trajectory() -> None:
    _assert_finite_trajectory("rossler")


def test_chen_attractor_produces_a_finite_trajectory() -> None:
    _assert_finite_trajectory("chen")


def test_sprott_attractor_produces_a_finite_trajectory() -> None:
    _assert_finite_trajectory("sprott")


def test_chua_attractor_produces_a_finite_trajectory() -> None:
    _assert_finite_trajectory("chua")


def test_halvorsen_attractor_produces_a_finite_trajectory() -> None:
    _assert_finite_trajectory("halvorsen")


def test_thomas_attractor_produces_a_finite_trajectory() -> None:
    _assert_finite_trajectory("thomas")


def test_aizawa_attractor_produces_a_finite_trajectory() -> None:
    _assert_finite_trajectory("aizawa")


def test_default_state_and_attractor_names_are_case_insensitive() -> None:
    from fluctara.audio.chaos import default_initial_state, max_stable_dt

    trajectory = chaos_trajectory("LORENZ", 0.001, None, 2)

    assert trajectory.shape == (2,)
    assert np.isfinite(trajectory).all()
    assert default_initial_state("LORENZ") == default_initial_state("lorenz")
    assert max_stable_dt("Rossler") == max_stable_dt("rossler")


def test_unknown_attractor_is_rejected() -> None:
    with pytest.raises(ValueError, match="unknown attractor type"):
        chaos_trajectory("unknown", 0.001, None, 2)


def test_modulation_handles_empty_and_constant_trajectories() -> None:
    empty = chaos_modulation("lorenz", 0.001, None, 0)
    constant = chaos_modulation("lorenz", 0.001, None, 1)

    assert empty.shape == (0,)
    assert empty.dtype == np.float32
    np.testing.assert_array_equal(constant, np.zeros(1, dtype=np.float32))


def test_modulation_normalizes_a_varying_trajectory() -> None:
    modulation = chaos_modulation("lorenz", 0.001, None, 8)

    assert modulation.dtype == np.float32
    assert float(modulation.min()) == pytest.approx(-1.0)
    assert float(modulation.max()) == pytest.approx(1.0)


def test_amplitude_law_is_nonnegative_and_preserves_shape() -> None:
    amplitude = chaos_amplitude("rossler", 0.001, None, 0.5, 0.75, 8)

    assert amplitude.shape == (8,)
    assert amplitude.dtype == np.float64
    assert np.isfinite(amplitude).all()
    assert np.all(amplitude >= 0.0)
