# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Statistical distribution functions tests
"""Tests for :mod:`fluctara.stats`.

Oracle values are from ``scipy.stats`` 1.18.0. The Rust extension and the scipy
floor return the same values by construction; these run against whichever
backend is loaded (``fluctara.stats._HAS_RUST``), so they lock the exact tails
regardless of build. The regression checks additionally prove the former
sigmoid/logit approximations are gone — the real tails differ from them by
factors of several.
"""

from __future__ import annotations

import math

import pytest

from fluctara import stats


class TestIncompleteBeta:
    def test_known_values(self) -> None:
        assert stats.reg_inc_beta(2.0, 3.0, 0.4) == pytest.approx(0.5248, abs=1e-9)
        assert stats.reg_inc_beta(0.5, 0.5, 0.3) == pytest.approx(0.369010119566, abs=1e-9)

    def test_bounds(self) -> None:
        assert stats.reg_inc_beta(2.0, 3.0, 0.0) == 0.0
        assert stats.reg_inc_beta(2.0, 3.0, 1.0) == 1.0

    def test_domain(self) -> None:
        assert math.isnan(stats.reg_inc_beta(-1.0, 3.0, 0.4))
        assert math.isnan(stats.reg_inc_beta(2.0, 0.0, 0.4))
        assert math.isnan(stats.reg_inc_beta(2.0, 3.0, 1.5))


class TestStudentT:
    def test_two_tailed_known_values(self) -> None:
        assert stats.student_t_two_tailed_p(2.0, 10.0) == pytest.approx(0.073388034771, abs=1e-9)
        assert stats.student_t_two_tailed_p(1.0, 5.0) == pytest.approx(0.363217467649, abs=1e-9)
        assert stats.student_t_two_tailed_p(3.5, 20.0) == pytest.approx(0.002255123153, abs=1e-9)

    def test_two_tailed_is_not_sigmoid(self) -> None:
        # The former approximation was 2*(1 - 1/(1+exp(-|t|))); for t=2 it gave
        # ~0.2384, whereas the true two-tailed p is ~0.0734.
        old_sigmoid = 2.0 * (1.0 - 1.0 / (1.0 + math.exp(-2.0)))
        real = stats.student_t_two_tailed_p(2.0, 10.0)
        assert real == pytest.approx(0.073388034771, abs=1e-9)
        assert abs(real - old_sigmoid) > 0.15

    def test_zero_and_symmetry(self) -> None:
        assert stats.student_t_two_tailed_p(0.0, 8.0) == pytest.approx(1.0, abs=1e-12)
        assert stats.student_t_sf(0.0, 8.0) == pytest.approx(0.5, abs=1e-12)
        assert stats.student_t_sf(-2.0, 10.0) == pytest.approx(
            1.0 - stats.student_t_sf(2.0, 10.0), abs=1e-12
        )

    def test_sf_known_value(self) -> None:
        assert stats.student_t_sf(2.0, 10.0) == pytest.approx(0.036694017385, abs=1e-9)

    def test_infinite_and_bad_df(self) -> None:
        assert stats.student_t_two_tailed_p(math.inf, 5.0) == 0.0
        assert math.isnan(stats.student_t_two_tailed_p(2.0, 0.0))
        assert math.isnan(stats.student_t_two_tailed_p(math.nan, 5.0))


class TestFDistribution:
    def test_known_values(self) -> None:
        assert stats.f_sf(3.0, 2.0, 9.0) == pytest.approx(0.100387728334, abs=1e-9)
        assert stats.f_sf(1.0, 3.0, 20.0) == pytest.approx(0.413251914062, abs=1e-9)
        assert stats.f_sf(5.0, 4.0, 30.0) == pytest.approx(0.003291294892, abs=1e-9)

    def test_anova_example(self) -> None:
        # F=15.2 on df=(2,9) → scipy p=0.0013012427.
        assert stats.f_sf(15.2, 2.0, 9.0) == pytest.approx(0.0013012427, abs=1e-8)

    def test_edges(self) -> None:
        assert stats.f_sf(0.0, 2.0, 9.0) == 1.0
        assert stats.f_sf(-1.0, 2.0, 9.0) == 1.0
        assert stats.f_sf(math.inf, 2.0, 9.0) == 0.0
        assert math.isnan(stats.f_sf(3.0, 0.0, 9.0))


class TestNormal:
    def test_cdf_known_values(self) -> None:
        assert stats.normal_cdf(0.0) == pytest.approx(0.5, abs=1e-15)
        assert stats.normal_cdf(1.0) == pytest.approx(0.841344746069, abs=1e-12)
        assert stats.normal_cdf(1.96) == pytest.approx(0.975002104852, abs=1e-12)
        assert stats.normal_cdf(-1.0) == pytest.approx(0.158655253931, abs=1e-12)

    def test_ppf_known_values(self) -> None:
        assert stats.normal_ppf(0.975) == pytest.approx(1.959963984540, abs=1e-10)
        assert stats.normal_ppf(0.5) == pytest.approx(0.0, abs=1e-12)
        assert stats.normal_ppf(0.99) == pytest.approx(2.326347874041, abs=1e-10)

    def test_ppf_round_trip(self) -> None:
        for z in (-2.3, -0.7, 0.4, 1.5, 3.1):
            assert stats.normal_ppf(stats.normal_cdf(z)) == pytest.approx(z, abs=1e-9)

    def test_ppf_bounds_and_domain(self) -> None:
        assert stats.normal_ppf(0.0) == -math.inf
        assert stats.normal_ppf(1.0) == math.inf
        assert math.isnan(stats.normal_ppf(-0.1))
        assert math.isnan(stats.normal_ppf(1.1))
        assert math.isnan(stats.normal_ppf(math.nan))

    def test_dprime_via_inverse_normal(self) -> None:
        # d' = Φ⁻¹(hit_rate) − Φ⁻¹(false_alarm_rate); the correct transform the
        # cognitive battery's logit approximation stood in for.
        d_prime = stats.normal_ppf(0.9) - stats.normal_ppf(0.2)
        assert d_prime == pytest.approx(2.1231727991, abs=1e-9)
