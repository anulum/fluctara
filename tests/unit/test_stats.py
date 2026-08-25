# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Statistical distribution functions tests
"""Tests for :mod:`fluctara.stats`.

Oracle values are from ``scipy.stats`` 1.18.0. CI runs these named public
contracts against both the compiled extension and the genuine SciPy fallback,
then combines their coverage.
"""

from __future__ import annotations

import math

import pytest

from fluctara import stats


def test_incomplete_beta_matches_known_value() -> None:
    assert stats.reg_inc_beta(2.0, 3.0, 0.4) == pytest.approx(0.5248, abs=1e-9)


def test_incomplete_beta_lower_bound_is_zero() -> None:
    assert stats.reg_inc_beta(2.0, 3.0, 0.0) == 0.0


def test_incomplete_beta_upper_bound_is_one() -> None:
    assert stats.reg_inc_beta(2.0, 3.0, 1.0) == 1.0


def test_incomplete_beta_rejects_nonpositive_first_shape() -> None:
    assert math.isnan(stats.reg_inc_beta(-1.0, 3.0, 0.4))


def test_incomplete_beta_rejects_nonpositive_second_shape() -> None:
    assert math.isnan(stats.reg_inc_beta(2.0, 0.0, 0.4))


def test_incomplete_beta_rejects_value_below_domain() -> None:
    assert math.isnan(stats.reg_inc_beta(2.0, 3.0, -0.1))


def test_incomplete_beta_rejects_value_above_domain() -> None:
    assert math.isnan(stats.reg_inc_beta(2.0, 3.0, 1.1))


def test_student_t_two_tailed_matches_known_value() -> None:
    assert stats.student_t_two_tailed_p(2.0, 10.0) == pytest.approx(0.073388034771, abs=1e-9)


def test_student_t_two_tailed_zero_is_one() -> None:
    assert stats.student_t_two_tailed_p(0.0, 8.0) == pytest.approx(1.0, abs=1e-12)


def test_student_t_two_tailed_infinite_statistic_is_zero() -> None:
    assert stats.student_t_two_tailed_p(math.inf, 5.0) == 0.0


def test_student_t_two_tailed_rejects_nonpositive_degrees() -> None:
    assert math.isnan(stats.student_t_two_tailed_p(2.0, 0.0))


def test_student_t_two_tailed_propagates_nan_statistic() -> None:
    assert math.isnan(stats.student_t_two_tailed_p(math.nan, 5.0))


def test_student_t_survival_matches_known_value() -> None:
    assert stats.student_t_sf(2.0, 10.0) == pytest.approx(0.036694017385, abs=1e-9)


def test_student_t_survival_zero_is_half() -> None:
    assert stats.student_t_sf(0.0, 8.0) == pytest.approx(0.5, abs=1e-12)


def test_student_t_survival_rejects_nonpositive_degrees() -> None:
    assert math.isnan(stats.student_t_sf(2.0, 0.0))


def test_f_survival_matches_known_value() -> None:
    assert stats.f_sf(3.0, 2.0, 9.0) == pytest.approx(0.100387728334, abs=1e-9)


def test_f_survival_nonpositive_statistic_is_one() -> None:
    assert stats.f_sf(0.0, 2.0, 9.0) == 1.0


def test_f_survival_infinite_statistic_is_zero() -> None:
    assert stats.f_sf(math.inf, 2.0, 9.0) == 0.0


def test_f_survival_rejects_nonpositive_numerator_degrees() -> None:
    assert math.isnan(stats.f_sf(3.0, 0.0, 9.0))


def test_f_survival_rejects_nonpositive_denominator_degrees() -> None:
    assert math.isnan(stats.f_sf(3.0, 2.0, 0.0))


def test_normal_cdf_zero_is_half() -> None:
    assert stats.normal_cdf(0.0) == pytest.approx(0.5, abs=1e-15)


def test_normal_cdf_matches_known_positive_value() -> None:
    assert stats.normal_cdf(1.96) == pytest.approx(0.975002104852, abs=1e-12)


def test_normal_ppf_matches_known_value() -> None:
    assert stats.normal_ppf(0.975) == pytest.approx(1.959963984540, abs=1e-10)


def test_normal_ppf_lower_bound_is_negative_infinity() -> None:
    assert stats.normal_ppf(0.0) == -math.inf


def test_normal_ppf_upper_bound_is_positive_infinity() -> None:
    assert stats.normal_ppf(1.0) == math.inf


def test_normal_ppf_rejects_probability_below_domain() -> None:
    assert math.isnan(stats.normal_ppf(-0.1))


def test_normal_ppf_rejects_probability_above_domain() -> None:
    assert math.isnan(stats.normal_ppf(1.1))


def test_normal_ppf_propagates_nan_probability() -> None:
    assert math.isnan(stats.normal_ppf(math.nan))


def test_normal_ppf_round_trips_normal_cdf() -> None:
    assert stats.normal_ppf(stats.normal_cdf(1.5)) == pytest.approx(1.5, abs=1e-9)


def test_inverse_normal_difference_matches_d_prime() -> None:
    d_prime = stats.normal_ppf(0.9) - stats.normal_ppf(0.2)

    assert d_prime == pytest.approx(2.1231727991, abs=1e-9)
