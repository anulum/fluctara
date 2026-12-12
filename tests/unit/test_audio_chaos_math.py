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


def test_attractor_ascii_lowering_matches_rust_and_rejects_non_ascii_casefolds(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Python uses ASCII-only lowering, matching Rust and rejecting non-ASCII Unicode folds."""
    from fluctara.audio import chaos as chaos_module
    from fluctara.audio import synthesizer
    from fluctara.audio.chaos import ChaosTrajectory, default_initial_state, max_stable_dt

    ascii_mixed = (
        ("LORENZ", "lorenz"),
        ("Rossler", "rossler"),
        ("ChEn", "chen"),
        ("SPROTT", "sprott"),
        ("Chua", "chua"),
        ("HALVORSEN", "halvorsen"),
        ("Thomas", "thomas"),
        ("AiZaWa", "aizawa"),
    )
    non_ascii_folds = (
        "ro\u00dfler",  # Latin small letter sharp s (casefolds to "rossler")
        "ro\u1e9eler",  # Latin capital letter sharp s (casefolds to "rossler")
        "\u017fprott",  # Latin small letter long s (casefolds to "sprott")
        "thoma\u017f",  # Latin small letter long s (casefolds to "thomas")
        "ro\u017f\u017fler",  # double long s (casefolds to "rossler")
        "halvor\u017fen",  # long s (casefolds to "halvorsen")
    )

    for variant, canonical in ascii_mixed:
        assert default_initial_state(variant) == default_initial_state(canonical)
        assert max_stable_dt(variant) == max_stable_dt(canonical)
        assert ChaosTrajectory(variant, 0.001, None).take(2).shape == (2,)

    if synthesizer._HAS_RUST:
        from fluctara_engine import RustChaosEngine

        for variant, canonical in ascii_mixed:
            assert RustChaosEngine.default_initial_state(variant) == default_initial_state(
                canonical
            )
            assert RustChaosEngine.max_stable_dt(variant) == max_stable_dt(canonical)
            RustChaosEngine(variant, 0.001)

        for folded in non_ascii_folds:
            assert folded.casefold() in chaos_module._ATTRACTORS
            with pytest.raises(ValueError, match="invalid attractor type"):
                RustChaosEngine(folded, 0.001)
            with pytest.raises(ValueError, match="invalid attractor type"):
                RustChaosEngine.default_initial_state(folded)
            with pytest.raises(ValueError, match="invalid attractor type"):
                RustChaosEngine.max_stable_dt(folded)

    # Verify both compiled-delegating and pure-Python fallback paths reject non-ASCII folds.
    for disable_rust in (False, True):
        if disable_rust:
            monkeypatch.setattr(synthesizer, "_HAS_RUST", False)
        for folded in non_ascii_folds:
            with pytest.raises(ValueError, match="unknown attractor type"):
                default_initial_state(folded)
            with pytest.raises(ValueError, match="unknown attractor type"):
                max_stable_dt(folded)
            with pytest.raises(ValueError, match="unknown attractor type"):
                chaos_trajectory(folded, 0.001, None, 2)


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
