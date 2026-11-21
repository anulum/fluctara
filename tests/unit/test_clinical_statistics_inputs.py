# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests for the clinical statistics input checks
"""The checks that keep the clinical calculators from inventing results."""

from __future__ import annotations

import pytest

from fluctara.clinicalvalidation import statistics_inputs as checks
from fluctara.clinicalvalidation.statistics_inputs import StatisticsInputError


def test_groups_need_two_values_and_some_spread() -> None:
    checks.require_two_groups([1.0, 2.0], [3.0, 4.0])
    with pytest.raises(StatisticsInputError) as small:
        checks.require_two_groups([1.0], [3.0, 4.0])
    assert str(small.value) == checks.NEEDS_TWO_VALUES
    with pytest.raises(StatisticsInputError):
        checks.require_two_groups([1.0, 2.0], [3.0])
    checks.require_group_spread([5.0, 5.0], [5.0, 6.0], checks.NO_GROUP_SPREAD_D)
    with pytest.raises(StatisticsInputError) as flat:
        checks.require_group_spread([5.0, 5.0], [7.0, 7.0], checks.NO_GROUP_SPREAD_T)
    assert str(flat.value) == checks.NO_GROUP_SPREAD_T


def test_pairs_line_up_and_their_differences_vary() -> None:
    checks.require_pairs([1.0, 2.0], [3.0, 4.0], 2)
    with pytest.raises(StatisticsInputError) as uneven:
        checks.require_pairs([1.0, 2.0], [3.0], 1)
    assert str(uneven.value) == checks.NEEDS_SAME_LENGTH
    with pytest.raises(StatisticsInputError) as one:
        checks.require_pairs([1.0], [3.0], 2)
    assert str(one.value) == checks.NEEDS_TWO_VALUES
    with pytest.raises(StatisticsInputError) as none:
        checks.require_pairs([], [], 1)
    assert str(none.value) == checks.NEEDS_A_PAIR
    checks.require_difference_spread([3.0, 5.0], [1.0, 2.0])
    with pytest.raises(StatisticsInputError) as same:
        checks.require_difference_spread([3.0, 5.0], [1.0, 3.0])
    assert str(same.value) == checks.NO_DIFFERENCE_SPREAD


def test_thresholds_and_sample_size_inputs_stay_in_range() -> None:
    checks.require_positive_threshold(0.5)
    for threshold in (0.0, -1.0):
        with pytest.raises(StatisticsInputError) as low:
            checks.require_positive_threshold(threshold)
        assert str(low.value) == checks.THRESHOLD_ABOVE_ZERO
    checks.require_sample_size_inputs(0.001, 0.05, 0.8)
    cases = [
        ((0.0, 0.05, 0.8), checks.EFFECT_ABOVE_ZERO),
        ((-0.5, 0.05, 0.8), checks.EFFECT_ABOVE_ZERO),
        ((0.5, 0.0, 0.8), checks.ALPHA_BETWEEN),
        ((0.5, 1.0, 0.8), checks.ALPHA_BETWEEN),
        ((0.5, 0.05, 0.0), checks.POWER_BETWEEN),
        ((0.5, 0.05, 1.0), checks.POWER_BETWEEN),
    ]
    for (effect, alpha, power), message in cases:
        with pytest.raises(StatisticsInputError) as refused:
            checks.require_sample_size_inputs(effect, alpha, power)
        assert str(refused.value) == message
