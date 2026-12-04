# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Native PGBOEngine binding tests
"""Regression and contract tests for the compiled RustPGBOEngine binding."""

from __future__ import annotations

import math

import fluctara_engine
import pytest


def test_pgbo_negative_kappa_frobenius_norm_is_nonnegative() -> None:
    """Frobenius norm must match ||h||_F >= 0 even when kappa is negative."""

    for traceless in (False, True):
        engine = fluctara_engine.RustPGBOEngine(
            n=4, alpha=0.5, kappa=-0.3, u_cap=10.0, traceless=traceless
        )
        engine.compute([0.0, 0.0, 0.0, 0.0], 0.01)
        out = engine.compute([0.1, 0.2, 0.3, 0.4], 0.01)
        direct_frob = math.sqrt(sum(v * v for v in out["h_munu"]))
        assert out["h_frob"] > 0.0
        assert math.isclose(out["h_frob"], direct_frob, rel_tol=1e-12, abs_tol=1e-12)
        assert math.isclose(engine.h_frob, direct_frob, rel_tol=1e-12, abs_tol=1e-12)
        if traceless:
            assert abs(out["h_trace"]) < 1e-12
        else:
            assert out["h_trace"] < 0.0


def test_pgbo_zero_dimension_traceless_is_finite() -> None:
    """Zero-dimensional traceless mode must return finite zeros without division by zero."""

    engine = fluctara_engine.RustPGBOEngine(n=0, traceless=True)
    out = engine.compute([], 0.01)
    assert out["u_mu"] == []
    assert out["h_munu"] == []
    assert out["u_norm"] == 0.0
    assert out["h_trace"] == 0.0
    assert out["h_frob"] == 0.0


def test_pgbo_constructor_and_inputs_fail_closed() -> None:
    """Invalid scalars, mismatched lengths, and non-positive dt raise ValueError."""

    with pytest.raises(ValueError, match="u_cap"):
        fluctara_engine.RustPGBOEngine(n=4, u_cap=0.0)
    with pytest.raises(ValueError, match="u_cap"):
        fluctara_engine.RustPGBOEngine(n=4, u_cap=-2.0)
    with pytest.raises(ValueError, match="alpha"):
        fluctara_engine.RustPGBOEngine(n=4, alpha=float("nan"))
    with pytest.raises(ValueError, match="kappa"):
        fluctara_engine.RustPGBOEngine(n=4, kappa=float("inf"))

    engine = fluctara_engine.RustPGBOEngine(n=4)
    with pytest.raises(ValueError, match="theta length"):
        engine.compute([0.0, 0.1], 0.01)
    with pytest.raises(ValueError, match="finite"):
        engine.compute([0.0, float("nan"), 0.2, 0.3], 0.01)
    with pytest.raises(ValueError, match="dt"):
        engine.compute([0.0, 0.1, 0.2, 0.3], 0.0)
    with pytest.raises(ValueError, match="dt"):
        engine.compute([0.0, 0.1, 0.2, 0.3], -0.05)
    with pytest.raises(ValueError, match="boundary potential length"):
        engine.set_boundary_potential([1.0, 2.0])
    with pytest.raises(ValueError, match="finite"):
        engine.set_boundary_potential([1.0, float("inf"), 3.0, 4.0])


def test_pgbo_boundary_potential_and_reset_round_trip() -> None:
    """Boundary potential drives u_mu and reset restores a clean zero state."""

    engine = fluctara_engine.RustPGBOEngine(n=4, alpha=0.5, kappa=0.3, u_cap=10.0)
    engine.set_boundary_potential([1.0, 2.0, 3.0, 4.0])
    out = engine.compute([0.0, 0.0, 0.0, 0.0], 0.01)
    assert out["u_norm"] > 0.0
    assert math.isclose(engine.u_norm, out["u_norm"], rel_tol=1e-12, abs_tol=1e-12)

    engine.reset()
    assert engine.u_norm == 0.0
    assert engine.h_frob == 0.0
