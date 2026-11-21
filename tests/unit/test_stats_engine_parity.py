# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Statistical distribution functions with and without the compiled engine
"""Every distribution function gives the same value with and without the compiled engine.

Each function is evaluated over a grid of ordinary and boundary arguments once on the
engine and once on the Python floor; finite results agree to a relative 1e-9 and
non-finite ones are non-finite on both. Defined only where the engine is installed.
"""

from __future__ import annotations

import math
from collections.abc import Callable

import pytest

import fluctara.stats as stats

if stats._HAS_RUST:
    GRIDS: dict[str, list[tuple[float, ...]]] = {
        "reg_inc_beta": [
            (a, b, x)
            for a in (0.5, 1.0, 2.5, 10.0)
            for b in (0.5, 1.0, 3.0, 20.0)
            for x in (0.0, 0.01, 0.3, 0.5, 0.99, 1.0, math.nan)
        ],
        "student_t_two_tailed_p": [
            (t, df) for t in (0.0, 0.5, 1.96, 5.0, -3.0, 40.0) for df in (1.0, 2.5, 10.0, 100.0)
        ],
        "student_t_sf": [
            (t, df) for t in (-2.0, 0.0, 1.0, 3.0, 30.0, math.inf) for df in (1.0, 5.0, 50.0)
        ],
        "f_sf": [
            (f, d1, d2)
            for f in (0.0, 0.5, 1.0, 4.0, 50.0)
            for d1 in (1.0, 3.0, 10.0)
            for d2 in (2.0, 10.0, 100.0)
        ],
        "normal_cdf": [(z,) for z in (-8.0, -3.0, -1.0, 0.0, 0.5, 2.0, 6.0, math.inf, math.nan)],
        "normal_ppf": [(p,) for p in (1e-9, 0.001, 0.025, 0.5, 0.9, 0.999999, math.inf, math.nan)],
    }

    def _both(
        monkeypatch: pytest.MonkeyPatch, function: Callable[..., float], args: tuple[float, ...]
    ) -> tuple[float, float]:
        """Evaluate ``function(*args)`` on the engine and on the Python floor."""
        monkeypatch.setattr(stats, "_HAS_RUST", True)
        native = function(*args)
        monkeypatch.setattr(stats, "_HAS_RUST", False)
        return native, function(*args)

    @pytest.mark.parametrize("name", sorted(GRIDS))
    def test_both_implementations_give_the_same_value(
        monkeypatch: pytest.MonkeyPatch, name: str
    ) -> None:
        """Finite values agree to a relative 1e-9; NaN on one side is NaN on the other."""
        function = getattr(stats, name)
        for args in GRIDS[name]:
            native, python = _both(monkeypatch, function, args)
            if math.isnan(native):
                assert math.isnan(python), (name, args)
            else:
                assert python == pytest.approx(native, rel=1e-9, abs=1e-12), (name, args)
